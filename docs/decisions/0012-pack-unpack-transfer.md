# ADR-0012 : `dcr pack` / `dcr unpack` — transfert de conversations entre bases DCR

> Date : 2026-09-05 | Statut : Accepted
>
> Accepté le 2026-09-05 (validation par l'utilisateur).
>
> **Cycle de vie** (voir ADR-0009) :
> - `Accepted` : validé par l'utilisateur, actif, immuable. La décision est suivie par le code.
>
> **Règle** : une ADR `Proposed` n'est pas implémentée tant qu'elle n'est pas `Accepted`.
> Une ADR `Accepted` ne se modifie pas en place — on crée une nouvelle ADR qui la supersede.

## Contexte

DCR indexe les conversations Devin Local depuis `sessions.db` (SQLite local, non
chiffré). Chaque machine a son propre `sessions.db` avec ses propres sessions.
Aujourd'hui, il n'existe aucun mécanisme pour transférer des conversations d'une
machine à l'autre : la base DCR (`dcr.db`) est strictement locale.

Le besoin : sélectionner des conversations sur la machine A et les importer dans
la base DCR de la machine B, pour consultation/recherche sur l'autre machine.

**Périmètre** : uniquement les conversations `source_type='devin_local'`. Les
conversations Cascade sont exclues — elles sont re-dérivables des fichiers `.pb`
présents sur disque, et le parser Cascade n'est plus enrichi (ADR-0005, Phase 1B
annulée). Transférer du Cascade serait dupliquer une source re-dérivable.

**Usage** : sélection, pas sauvegarde globale. L'utilisateur choisit quelles
conversations récupérer. Par défaut = toutes les `devin_local`, mais des filtres
permettent de restreindre (par id, projet, date).

## Decision

Ajouter deux commandes CLI : `dcr pack` (export) et `dcr unpack` (import).

### D1 — Format : SQLite compressé (gzip)

Le bundle est un fichier SQLite (extension `.dcrpack`) contenant le **même
schéma** que `dcr.db` (tables `conversations`, `rounds`, `steps`, `checkpoints`,
`tool_calls`), mais **sans les tables FTS5 ni les triggers** — ceux-ci sont
reconstruits à l'import via les triggers existants dans la base cible. Le
fichier SQLite est compressé en gzip pour réduire la taille (les conversations
sont textuelles, gzip est efficace).

**Pourquoi SQLite plutôt que JSON ?**
- Le schéma est déjà SQLite — pas de couche de sérialisation à écrire/maintenir.
- Les relations parent→enfant sont natives (foreign keys).
- `ATTACH DATABASE` permet de copier des lignes via SQL direct (pas de
  sérialisation Python intermédiaire).
- Compression gzip sur le fichier final — taille comparable à du JSON compressé.

**Pourquoi pas une copie brute de `dcr.db` ?**
- `dcr.db` contient les conversations Cascade + les tables FTS5 + les triggers.
- On ne veut exporter que les `devin_local` sélectionnées, pas toute la base.
- Un bundle propre (schéma données seules, sans FTS5/triggers) est plus portable
  et indépendant de la version de schéma FTS5.

### D2 — `dcr pack` : sélection + export

```
dcr pack [-o archive.dcrpack]                       # toutes les devin_local
dcr pack <id_or_uuid...> [-o archive.dcrpack]       # une ou plusieurs conversations
dcr pack --project <path> [-o archive.dcrpack]      # filtrer par projet
dcr pack --date-from <date> [--date-to <date>]      # filtrer par date
```

- Filtres identiques à `dcr list` / `dcr search` (`--project`, `--date-from`,
  `--date-to`), plus la sélection positionnelle par id/uuid (comme `dcr show`).
- `--source-type` est forcé à `devin_local` en interne — pas exposé.
- Sortie stdout par défaut (binaire gzip), fichier avec `-o`.
- Le bundle contient un header (table `_meta` avec version de format + date de
  création + nombre de conversations) pour la forward-compatibilité.

### D3 — `dcr unpack` : import

```
dcr unpack <archive.dcrpack> [--dry-run]
```

- **Conflit sur `cascade_id`** : `update` par défaut (remplace la conversation
  existante, préserve son `id` numérique — mirroir de `index_trajectory`).
  Les doublons ne sont pas un problème pratique : les `cascade_id` sont les UUID
  de session du `sessions.db` source, uniques par machine. Le cas réaliste est
  le ré-import du même bundle (idempotent : re-importer donne le même résultat).
  Pas de flag `--on-conflict` pour l'instant — `update` suffit.
- **`--dry-run`** : liste les conversations qui seraient importées (cascade_id,
  title, source) sans rien écrire.
- Les `id` autoincrement ne sont **pas** préservés — SQLite en attribue de
  nouveaux à l'insertion. Les relations parent→enfant (`steps.conversation_id`,
  `tool_calls.step_id`, `tool_calls.result_step_id`) sont recréées à l'insertion,
  comme le fait déjà `index_trajectory` (remapping via `lastrowid`).
- Les triggers FTS5 de la base cible se déclenchent à l'insert → la recherche
  fonctionne gratuitement après import, sans rebuild manuel.

### D4 — Exemption sync : colonne `imported`

**Problème** : sur la machine cible, les conversations importées n'ont pas de
ligne correspondante dans le `sessions.db` local. `_sync_devin_local` archive
toute conversation absente de `sessions.db` → les imports seraient archivés au
premier `dcr sync`.

**Solution** : ajout d'une colonne `imported INTEGER DEFAULT 0` (migration
idempotente via `ALTER TABLE`, comme les colonnes ADR-0005). `dcr unpack` met
`imported=1` sur les conversations insérées. `_sync_devin_local` skip
l'archivage des `imported=1` (elles ne sont pas censées être dans le
`sessions.db` local).

**Pourquoi pas une table séparée ?** Dupliquerait le schéma, casserait
`search`/`list`/`show`/`serve` qui interrogent `conversations`. Une colonne est
minimaliste et transparente pour tout le code existant.

### D5 — Module `src/dcr/pack.py`

Logique de pack/unpack isolée dans `src/dcr/pack.py` (fonctions
`pack_conversations`, `unpack_bundle`). `cli.py` reste fin — les commandes
`cmd_pack` / `cmd_unpack` délèguent à ce module. Mirroir de l'architecture
existante (`serve.py` pour `dcr serve`, `html_render.py` pour `dcr html`).

## Conséquences

**Positives** :
- Transfert de conversations Devin Local entre machines (cas d'usage principal).
- Format SQLite : pas de sérialisation custom, relations natives, `ATTACH` pour
  copie SQL directe.
- FTS5 reconstruit automatiquement via les triggers existants.
- `imported=1` protège les imports de l'archivage au sync.
- Ré-import idempotent (même bundle → même résultat).

**Négatives** :
- Une colonne supplémentaire (`imported`) + migration idempotente.
- Un module supplémentaire (`src/dcr/pack.py`) + 2 commandes CLI.
- Le bundle est binaire (gzip) — pas lisible directement sans `dcr unpack` ou
  `gunzip | sqlite3`.

**Risques** :
- Conflit `cascade_id` non géré au-delà de `update` → acceptable (les UUID de
  session sont uniques par machine ; le ré-import est idempotent). Si le besoin
  apparaît, une ADR ultérieure ajoutera `--on-conflict skip|fail`.
- Sync qui archive les imports → mitigé par `imported=1` (D4).

## Alternatives considérées

1. **JSON bundle** — rejeté : couche de sérialisation à écrire/maintenir, pas de
   relations natives, moins efficace en volume que SQLite+gzip.
2. **Copie brute de `dcr.db`** — rejeté : exporte tout (Cascade + FTS5 +
   triggers), pas de sélection, couplé à la version de schéma FTS5.
3. **JSONL (une conversation par ligne)** — rejeté : moins lisible que SQLite
   pour inspection, pas d'avantage sur SQLite+gzip pour le transfert.
4. **Table séparée pour les imports** — rejeté (D4) : dupliquerait le schéma,
   casserait search/list/show/serve.
5. **Pas d'exemption sync** — rejeté : un `dcr sync` oublié archive tous les
   imports. Fragile, mauvaise UX.

## References

- ADR-0005 : schéma unifié `source_type` (cascade/devin_local) — base du filtrage
  `source_type='devin_local'` pour `dcr pack`.
- ADR-0009 : cycle de vie des ADRs (Proposed → Accepted).
- ADR-0010 : `dcr serve` — évolution future multi-sélection référencée ci-dessus.
- ADR-0011 : support Windows — les chemins plateforme-aware s'appliquent au
  bundle (sortie stdout/fichier, pas de chemin hardcodé).
