# ADR-0013 : `dcr backup` / `dcr restore` — sauvegarde et restauration de la base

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

La base DCR (`dcr.db`) est une **archive permanente** — 216+ conversations, 26000+
steps, jamais supprimées. C'est une donnée précieuse et irremplaçable (les
conversations Devin Local ne sont plus dans `sessions.db` après archivage par
Devin Desktop).

Plusieurs opérations peuvent modifier la base de façon destructive :
- `dcr unpack` (ADR-0012) — insère/remplace des conversations
- `dcr sync` — archive des conversations (réversible mais perturbant)
- Tout bug dans une migration de schéma future

Aujourd'hui, il n'existe **aucun mécanisme de sauvegarde**. L'utilisateur doit
copier manuellement le fichier `dcr.db`, ce qui est fragile car :

1. **WAL mode** — `indexer.py` active `PRAGMA journal_mode = WAL`. Un simple
   copier-coller de `dcr.db` peut être **inconsistant** s'il existe un
   `dcr.db-wal` non checkpointé (données en attente non écrites dans le fichier
   principal). La copie serait tronquée ou corrompue.
2. **Pas de versioning** — pas de moyen de savoir quand la backup a été prise
   ni par rapport à quel état de la base.

## Decision

Ajouter deux commandes CLI : `dcr backup` et `dcr restore`.

### D1 — `dcr backup` : copie consistante via API online backup

```
dcr backup [-o backup.db]    # par défaut : dcr.db.YYYYMMDD-HHMMSS à côté de la DB
```

Utilise `sqlite3.Connection.backup()` — l'API online backup de SQLite qui :
- Copie la base **de façon consistante** même en WAL mode (gère le WAL
  checkpoint automatiquement).
- Fonctionne même si la base est en cours d'utilisation (lectures concurrentes
  possibles pendant la backup).
- Produit un fichier SQLite **complet et fonctionnel** (pas un dump texte —
 可直接 ouvert avec `sqlite3` ou `dcr --db backup.db status`).

**Nom par défaut** : `dcr.db.YYYYMMDD-HHMMSS` dans le même répertoire que la DB
courante. Permet de garder plusieurs backups chronologiques sans collision.

**Métadonnées** : la backup est une copie bit-exact de la DB (y compris le
`PRAGMA user_version` quand il existera). Pas de table `_meta` ajoutée — la
backup est une DB DCR normale, interrogeable avec toutes les commandes `dcr`.

### D2 — `dcr restore` : restauration avec safety check

```
dcr restore <backup.db>              # restore avec confirmation
dcr restore <backup.db> --force      # restore sans confirmation
```

Procédure :
1. **Valide** que `backup.db` est un fichier SQLite lisible (ouvre, vérifie
   que les tables DCR sont présentes).
2. **Vérifie** le nombre de conversations dans la backup vs la DB courante.
   Si la DB courante a **plus** de conversations que la backup (potentielle
   perte de données), refuse sans `--force`.
3. **Écrase** la DB courante : copie la backup vers le chemin de la DB courante
   (en écrasant `dcr.db`, `dcr.db-wal`, `dcr.db-shm`).

**Pas de backup automatatique avant restore** — l'utilisateur est responsable
de ses backups. Le safety check (étape 2) est le filet minimal. `--force`
outrepasse.

### D3 — Implémentation dans `pack.py`

Les fonctions `backup_database()` et `restore_database()` sont ajoutées à
`src/dcr/pack.py` (déjà le module de gestion de DB). `cli.py` délègue via
`cmd_backup` / `cmd_restore`. Pas de nouveau module — backup/restore est
proche de pack/unpack (manipulation de fichiers DB).

## Conséquences

**Positives** :
- Sauvegarde consistante même en WAL mode (API SQLite, pas de copie de fichier
  manuelle fragile).
- Safety check avant restore (perte de données potentielle détectée).
- Backup interrogeable avec toutes les commandes `dcr --db backup.db ...`.
- Prérequis pour tester `dcr unpack` sur des données réelles sans risque.

**Négatives** :
- Deux commandes CLI supplémentaires (12 subcommands au total).
- La backup est une copie complète (pas incrémentale) — ~13 MB pour la DB
  actuelle, acceptable.

**Risques** :
- Restore écrase la DB courante → mitigé par safety check + `--force` requis
  pour outrepasser.
- Backup pendant une écriture concurrente (`dcr sync` en parallèle) → l'API
  online backup de SQLite gère ce cas (c'est son but).

## Alternatives considérées

1. **Copie de fichier manuelle (`cp dcr.db backup.db`)** — rejeté : inconsistant
   en WAL mode si `dcr.db-wal` existe et n'est pas checkpointé.
2. **`VACUUM INTO 'backup.db'`** — alternative valide à l'API backup, mais
   moins flexible (pas de progression, pas de copie pendant écriture
   concurrente). L'API `Connection.backup()` est plus robuste.
3. **Dump texte (`sqlite3 .dump`)** — rejeté : lent à restaurer, pas
   interrogeable directement, perd les index FTS5 (il faudrait les recréer).
4. **Backup automatique avant chaque `dcr unpack`** — rejeté : trop magique,
   l'utilisateur peut ne pas vouloir de backup à chaque fois. Le backup est
   explicite et sous le contrôle de l'utilisateur.

## References

- ADR-0012 : `dcr pack` / `dcr unpack` — le cas d'usage principal qui rend le
  backup nécessaire (test d'unpack sur données réelles sans risque).
- ADR-0011 : support Windows — `Connection.backup()` est cross-platform, pas
  de problème de chemin.
- Python docs : `sqlite3.Connection.backup()` —
  https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup
