# PLAN — `dcr serve` (serveur HTTP local + refresh + panneau détail)

> Source : demande utilisateur (session 2026-08-18) | Branche : `features/dcr-serve`

## Contexte

`dcr html` génère aujourd'hui un fichier statique (`conversations.html`) — pas de
mécanisme de refresh. L'utilisateur veut pouvoir rafraîchir le tableau sans relancer
la commande manuellement + recharger le navigateur, et pouvoir cliquer une ligne pour
voir le détail d'une conversation dans un panneau latéral.

Décision : ajouter une commande `dcr serve` qui lance un mini serveur HTTP local
(stdlib `http.server`, aucune nouvelle dépendance). Le tableau se rafraîchit via un
bouton qui appelle `/api/conversations` (déclenche un `sync()` complet puis renvoie
les données à jour). Un panneau latéral s'ouvre au clic sur une ligne et affiche la
vue "summary" (métadonnées + dernier checkpoint).

Cette décision est distincte d'ADR-0004 (MCP rejeté) : le MCP était pour la
consommation par un agent IA avec coût token permanent ; ici c'est de la
consommation visuelle humaine via navigateur, sans coût token. Voir ADR-0010.

## Requirements

- R1 : Nouvelle commande `dcr serve` lançant un serveur HTTP local sur `127.0.0.1`
- R2 : `GET /` sert une page HTML (tableau overview + bouton Refresh + panneau latéral)
- R3 : `GET /api/conversations` déclenche `idx.sync()` puis renvoie JSON des
  conversations (mêmes colonnes que `cmd_html` actuel)
- R4 : Bouton "Refresh" dans la page appelle `/api/conversations` et re-render le
  tableau sans recharger la page (tri colonnes préservé ou réinitialisé — voir clarify)
- R5 : `GET /api/conversation/<db_id>/summary` renvoie JSON : métadonnées +
  dernier checkpoint (user_intent, session_summary, code_change_summary,
  memory_summary, edited_files)
- R6 : Clic sur une ligne ouvre un panneau latéral (right drawer) affichant la vue
  summary rendue en HTML
- R7 : Serveur bind `127.0.0.1` uniquement par défaut, pas d'auth (local-only —
  voir ADR-0010). Toute adresse non-loopback (hors `127.0.0.0/8` et `::1`) est
  refusée au démarrage sauf flag `--allow-network` explicite + warning.
- R8 : `dcr serve --port <N>` (défaut 8765) + `--host <addr>` (défaut
  `127.0.0.1`, refus non-loopback sans `--allow-network`) + `--allow-network`
  (opt-in pour bind `0.0.0.0` ou autre interface, avec warning) + `--no-sync`
  (skip sync initial)
- R9 : `dcr serve --open` ouvre le navigateur par défaut au démarrage
- R10 : `dcr html` reste inchangé (génération statique conservée pour usage non-interactif)

## Off-limits zones

- `src/dcr/decrypt.py`, `src/dcr/parser.py`, `src/dcr/devin_local.py` — ne pas
  modifier (le serveur consomme l'indexer, pas les sources)
- `src/dcr/server.py` (MCP rejeté) — ne pas ressusciter ; le nouveau serveur HTTP
  vit dans un nouveau module `src/dcr/serve.py`
- `docs/decisions/0004-cli-over-mcp.md` — ne pas modifier (ADR-0010 la complète,
  ne la supersedé pas)
- Schéma SQLite — aucune migration (le serveur lit l'existant)

## Phases

### Phase 1 : Serveur HTTP + commande `dcr serve` + refresh tableau

**Objectif** : Lancer `dcr serve`, ouvrir le navigateur, voir le tableau overview
avec un bouton Refresh qui re-synchronise et met à jour le tableau sans reload.

**Taches** :
- [x] 1.1 Créer `src/dcr/html_render.py` — module partagé de rendu HTML.
  Fonction `render_overview_html(convs, *, with_refresh_button=False) -> str`
  retourne un fragment HTML (stats + tableau + script de tri), encapsulé par
  `cmd_html` (page complète) et `serve.py` (page avec bouton refresh + JS
  fetch). Évite l'import circulaire `cli.py` ↔ `serve.py`.
- [x] 1.2 Créer `src/dcr/serve.py` — module serveur HTTP (stdlib
  `http.server.ThreadingHTTPServer` + `BaseHTTPRequestHandler`). Handler
  `do_GET` routing via `urllib.parse.urlparse` :
  - `GET /` → page HTML complète (appel `render_overview_html` avec
    `with_refresh_button=True`, données pré-rendues via `list_conversations`
    effectué au démarrage de `cmd_serve` — sync sauf si `--no-sync`)
  - `GET /api/conversations` → JSON (voir 1.4)
  - autre → 404
  Bind `127.0.0.1` par défaut. Refuser toute host non-loopback (hors
  `127.0.0.0/8` et `::1`) sans `--allow-network`.
- [x] 1.3 Refactorer `cmd_html` dans `cli.py` pour appeler
  `render_overview_html` (page complète = doctype + head + body + fragment).
  Comportement inchangé, tests CLI existants doivent rester verts.
- [x] 1.4 Endpoint `GET /api/conversations` : ouvre `Indexer`, `init_schema()`,
  `sync()`, `list_conversations(limit=500)`, renvoie JSON
  `{"conversations": [...], "sync_info": {...}, "generated_at": "..."}`.
  **Verrou de concurrence** : `threading.Lock` autour du bloc
  `sync()` + `list_conversations` (empêche double-sync parallèle sous
  `ThreadingHTTPServer`). Gère erreurs (500 + message JSON).
- [x] 1.5 Page HTML servie par `GET /` : **sync + re-render à chaque requête**
  (un reload navigateur F5 déclenche un sync complet, pas juste une relecture
  DB) + bouton "Refresh" (barre en haut). JS :
  `fetch('/api/conversations')` → re-construit `<tbody>` à partir du JSON.
  Indicateur de chargement pendant le fetch (bouton désactivé + "Syncing...").
  Tri colonnes réinitialisé au refresh (voir clarify Q1).
  **Ajustement (session 2026-08-18)** : la page n'est plus un snapshot figé
  au démarrage — `GET /` sync + lit la DB à chaque hit pour qu'un reload
  navigateur reflète toujours les dernières sources. Le bouton Refresh fait
  la même chose (sync via `/api/conversations`) mais met à jour le tableau
  sans reload. Les deux partagent le même verrou anti-double-sync.
- [x] 1.6 Ajouter sous-commande `serve` dans `cli.py` (`cmd_serve`) : args
  `--port` (défaut 8765), `--host` (défaut 127.0.0.1), `--allow-network`
  (opt-in non-loopback + warning), `--no-sync`, `--open` (ouvre navigateur via
  `webbrowser.open`). Affiche l'URL + port effectif au démarrage
  (`server.server_address[1]`).
- [x] 1.7 Tests `tests/test_serve.py` (stdlib `urllib.request`, pas de
  `requests` — zéro nouvelle dépendance) : handler routing (200/404),
  endpoint `/api/conversations` renvoie JSON valide avec conversations, sync
  déclenché, erreurs gérées (500), `--host 0.0.0.0` refusé sans
  `--allow-network`. **Monkeypatcher** `dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB`
  vers chemin inexistant (comme `tests/test_cli.py` test_cli_sync) pour éviter
  d'indexer la vraie base. `ThreadingHTTPServer` sur port 0, parser le port
  depuis la sortie stdout de `cmd_serve`.
- [x] 1.8 Tests `tests/test_cli.py` : `dcr serve --help` présent, args parsés
  (`--port`, `--host`, `--allow-network`, `--no-sync`, `--open`).

**Verification** :
- [auto] ✅ `.venv/bin/pytest tests/test_serve.py tests/test_cli.py tests/test_indexer.py -v` (106 passed)
- [auto] ✅ `.venv/bin/pytest tests/test_cli.py -k html -v` (régression `cmd_html`, 2 passed)
- [auto] ✅ Smoke test : `dcr serve --port 0 --no-sync` démarre, parse le port
  effectif depuis stdout, `urllib.request.urlopen` sur
  `http://127.0.0.1:<port>/api/conversations` renvoie 200 + JSON valide
  (test_serve_smoke_cmd_serve)
- [manual] Lancer `dcr serve --open`, cliquer Refresh, vérifier que le tableau se
  met à jour après un sync (navigateur) — validé Playwright + utilisateur 2026-08-18

**ADR** : ADR-0010 (serveur HTTP local pour overview interactif)

#### Métadonnées

```yaml
ui: true
model: true
feature_types: []
```

#### Clarifications

- **Q1** : Le tri des colonnes doit-il être préservé après un refresh, ou
  réinitialisé à l'ordre par défaut (created_at DESC) ? → **R** : réinitialisé
  (le refresh apporte des données fraîches, l'ordre par défaut est le plus
  pertinent ; préserver le tri ajoute de la complexité JS pour un bénéfice
  marginal).
- **Q2** : Pendant le sync (peut durer quelques secondes), quel indicateur de
  chargement ? → **R** : bouton Refresh désactivé + spinner texte "Syncing..."
  (pas d'overlay plein écran, le tableau existant reste visible jusqu'à
  l'arrivée des nouvelles données).
- **Q3** : `--open` doit-il être le défaut ? → **R** : non, opt-in (`--open`).
  L'utilisateur peut vouloir juste démarrer le serveur sans ouvrir de
  navigateur (ex: serveur déjà ouvert dans un onglet).

#### Checklists de spec

Aucun `feature_type` applicable (phase 1 = refresh d'un tableau existant, pas
de filtres/recherche/crud/pwa). Le refresh est un pattern de data-fetching
simple, pas couvert par les checklists existantes.

#### Cohérence modèle

- Requirement R3 (liste conversations) → réutilise `Indexer.list_conversations()`
  (existant, renvoie `list[dict]` avec colonnes id/cascade_id/trajectory_id/
  title/step_count/round_count/checkpoint_count/project_path/git_branch/model/
  created_at/updated_at/pb_mtime/indexed_at/archived/archived_at/source_type/
  agent_mode/credit_cost/acu_cost). Seul le sous-ensemble nécessaire au tableau
  est utilisé par le rendu. Cohérent — aucune nouvelle colonne nécessaire.
- Requirement R3 (sync) → réutilise `Indexer.sync()` (existant, auto-dispatch
  Cascade + Devin Local, archive au lieu de supprimer). Cohérent.
- Aucune incohérence spec → modèle détectée.

#### Scénarios UX critiques

1. "Utilisateur lance `dcr serve --open` → le navigateur s'ouvre sur
   `http://127.0.0.1:8765/` et affiche le tableau overview à jour"
2. "Utilisateur clique 'Refresh' → le bouton se désactive, 'Syncing...' apparaît,
   après ~3s le tableau se met à jour avec les nouvelles conversations sans
   recharger la page"
3. "Utilisateur clique 'Refresh' pendant qu'un sync tourne → le bouton reste
   désactivé, pas de double-sync déclenché"
4. "Le sync échoue (ex: sessions.db verrouillée) → message d'erreur affiché en
   haut du tableau, le tableau existant reste visible (pas de page blanche)"

---

### Phase 2 : Panneau latéral — vue summary au clic sur une ligne

**Objectif** : Cliquer une ligne du tableau ouvre un panneau latéral (right
drawer) affichant la vue summary de la conversation (métadonnées + dernier
checkpoint).

**Taches** :
- [x] 2.1 Ajouter méthode `Indexer.get_conversation_summary(db_id: int) ->
  dict | None` : renvoie `{"conversation": {métadonnées}, "last_checkpoint":
  {user_intent, session_summary, code_change_summary, memory_summary,
  edited_files (list[str]), conversation_title} | None}`. Dernier checkpoint
  via `ORDER BY step_index DESC, checkpoint_index DESC LIMIT 1` (tie-break sur
  `checkpoint_index` — voir review). `edited_files` stocké en base comme
  `"\n".join(...)` → retourner comme liste (`[f for f in val.split("\n") if
  f.strip()]`). Pas de sync (lecture seule, rapide). Cette méthode est une
  primitive partagée : le futur `dcr export --mode summary` (ADR-0009 pending)
  pourra la réutiliser — non implémenté dans ce chantier (scope limité).
- [x] 2.2 Endpoint `GET /api/conversation/<int:db_id>/summary` dans `serve.py` :
  routing via `re.fullmatch(r'/api/conversation/(\d+)/summary', path)`. 400 si
  id non entier, 404 si `get_conversation_summary` retourne `None`, sinon JSON.
- [x] 2.3 UI panneau latéral dans la page HTML : drawer fixe à droite
  (width ~480px), slide-in au clic sur une ligne, bouton fermer (×). Render
  HTML du summary : titre, métadonnées (projet, branche, modèle, dates,
  counts), dernier checkpoint (user_intent, session_summary, code_change,
  memory, edited_files en liste `<ul>`). Échappement HTML systématique
  (`html.escape`). Ajouter attribut `data-id="<db_id>"` sur chaque `<tr>` pour
  le clic JS.
- [x] 2.4 JS : clic sur `<tr>` → lit `data-id` →
  `fetch('/api/conversation/<id>/summary')` → render dans le panneau.
  Indicateur de chargement pendant le fetch. Échap ou clic sur overlay ferme
  le panneau. Clic sur une autre ligne remplace le contenu (pas de
  fermeture/ouverture).
- [x] 2.5 Tests `tests/test_serve.py` : endpoint summary renvoie JSON valide
  (structure `{"conversation": ..., "last_checkpoint": ...}`), 400 sur id
  non-entier, 404 sur id inexistant, `edited_files` bien une liste. Tests
  `tests/test_indexer.py` : `get_conversation_summary` (id existant, id
  inexistant, conversation sans checkpoint → `last_checkpoint: None`,
  tie-break `checkpoint_index`).

**Verification** :
- [auto] ✅ `.venv/bin/pytest tests/test_serve.py tests/test_indexer.py -v` (62 passed)
- [manual] Lancer `dcr serve --open`, cliquer une ligne, vérifier que le
  panneau s'ouvre avec métadonnées + dernier checkpoint, Échap ferme le
  panneau (navigateur) — validé Playwright + utilisateur 2026-08-19

#### Métadonnées

```yaml
ui: true
model: true
feature_types: []
```

#### Clarifications

- **Q1** : Le panneau montre-t-il aussi les counts (steps/rounds/checkpoints) ? →
  **R** : oui, dans la section métadonnées (déjà présentes dans
  `list_conversations`, mais le panneau les re-render pour lisibilité).
- **Q2** : Si la conversation n'a aucun checkpoint, que montre le panneau ? →
  **R** : section "Dernier checkpoint" absente, message "Aucun checkpoint
  enregistré" à la place.
- **Q3** : Le panneau se ferme-t-il au clic sur une autre ligne (remplacement)
  ou faut-il fermer puis rouvrir ? → **R** : remplacement direct (le panneau
  se met à jour avec la nouvelle conversation, pas de fermeture/ouverture
  intermédiaire).

#### Checklists de spec

Aucun `feature_type` applicable (vue détail read-only, pas crud/filters/
search/pwa).

#### Cohérence modèle

- Requirement R5 (summary) → nouvelle méthode `get_conversation_summary` lit
  `conversations` (métadonnées) + `checkpoints` (dernier par step_index DESC).
  Schéma existant cohérent : `checkpoints` a user_intent, session_summary,
  code_change_summary, memory_summary, edited_files, conversation_title.
- Aucune incohérence détectée.

#### Scénarios UX critiques

1. "Utilisateur clique une ligne → le panneau s'ouvre en slide-in à droite
   avec métadonnées + dernier checkpoint de la conversation"
2. "Utilisateur clique une autre ligne → le panneau se met à jour avec la
   nouvelle conversation (pas de fermeture/ouverture)"
3. "Utilisateur appuie sur Échap ou clique l'overlay → le panneau se ferme"
4. "Utilisateur clique une conversation sans checkpoint → le panneau affiche
   les métadonnées + 'Aucun checkpoint enregistré'"

---

## ADRs crees

- ADR-0010 : Serveur HTTP local pour overview interactif —
  `docs/decisions/0010-local-http-server.md`

## Risques identifies

- **Risque sécurité** : bind réseau involontaire exposerait les conversations
  (code/secret projet) sur le LAN. **Mitigation** : défaut `127.0.0.1`,
  refuser `0.0.0.0` sans flag `--allow-network` explicite + warning au
  démarrage (ADR-0010).
- **Risque perf** : sync complet à chaque refresh peut prendre plusieurs
  secondes (scan disque + parse .pb). **Mitigation** : indicateur de
  chargement, bouton désactivé pendant sync, sync incrémental déjà en place
  (mtime+size skip). Pas de sync automatique en arrière-plan (l'utilisateur
  déclenche).
- **Risque régression** : factoriser le rendu HTML de `cmd_html` pourrait
  casser la génération statique. **Mitigation** : `cmd_html` appelle la
  fonction factorisée dans `html_render.py`, tests CLI existants doivent
  rester verts (vérification `[auto]` dédiée `pytest tests/test_cli.py -k html`).
- **Risque dépendance** : ajouter Flask/FastAPI alourdirait le projet pour
  un besoin simple. **Mitigation** : stdlib `http.server` uniquement, zéro
  nouvelle dépendance (ADR-0010).

## Questions ouvertes

- Faut-il prévoir un auto-refresh périodique (ex: toutes les 60s) en plus du
  bouton manuel ? Pas dans ce chantier — pourrait être une option `--auto-refresh
  <sec>` ultérieure si besoin.
- `pyproject.toml` conserve une dépendance `mcp` et un entry point
  `devin-conversations-retriever = "dcr.server:main"` pointant vers
  `server.py` (MCP rejeté, module inexistant). Nettoyage hors scope de ce
  chantier (à faire dans le cadre d'ADR-0004).
- `docs/index.md`, `.devin/AGENTS.md`, `README.md` référencent `src/dcr/server.py`
  (MCP) qui n'existe pas. La règle `update-docs` (fin de phase 1) mettra à jour
  ces références pour pointer vers `src/dcr/serve.py`.
