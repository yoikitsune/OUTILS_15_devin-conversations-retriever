# Outils disponibles pour ce projet — capacités et limites

> Revue le 2026-12-07. Cette mémoire ne décrit que l'outillage utile à la configuration et au diagnostic de Devin dans ce projet.

## Chemins canoniques

| Élément | Chemin |
|---|---|
| Repo courant | `/home/julien/Projets/Outils/devin-conversations-retriever` |
| Venv | `.venv/` dans le repo |
| Archive DCR | `~/.local/share/dcr/dcr.db` |
| Mémoire devin-self-config | `.devin/memory/devin-self-config/` |
| Source Cascade legacy | fichiers `.pb` chiffrés sous `~/.codeium/windsurf/cascade/` |
| Source Devin Local | `~/.local/share/devin/cli/sessions.db` |

## Commandes valides

| Commande | Usage | Notes |
|---|---|---|
| `.venv/bin/pytest tests/ -q` | Suite déterministe rapide | Lane par défaut ; isole les vraies sources utilisateur et skippe les tests `real` |
| `.venv/bin/python -m pytest tests/ -q --run-real -m real` | Smoke lane sur données réelles | Opt-in uniquement ; échantillons bornés, jamais la suite complète sur le vrai `sessions.db` |
| `.venv/bin/dcr sync` | Synchroniser l'archive | Archive incrémentale permanente |
| `.venv/bin/dcr search "query"` | Recherche FTS5 | Supporte filtres projet/source/table |
| `.venv/bin/dcr list` | Lister les conversations | Options `--kind`, `--origin`, `-p` |
| `.venv/bin/dcr show <id>` | Aperçu terminal | IDs numériques DCR, UUIDs Cascade et slugs Devin supportés |
| `.venv/bin/dcr export <id>` | Export dialogue | `--mode full` pour audit/debug |
| `.venv/bin/dcr status` | Statistiques archive | Utiliser `--no-sync` dans les tests ou diagnostics qui ne doivent pas synchroniser |
| `.venv/bin/dcr serve` | Interface HTTP locale | Serveur interactif, pagination et drawer |
| `.venv/bin/dcr pack/unpack` | Transfert entre archives | Bundles SQLite compressés |
| `.venv/bin/dcr backup/restore` | Sauvegarde/restauration | Voir ADR-0012/0013 |
| `devin rules list` | Vérifier les rules réellement découvertes | À préférer à une simple lecture de fichiers |
| `devin skills list` | Vérifier les skills réellement découverts | Les workflows Cascade n'y apparaissent pas |

## Pièges connus

- La base DCR est une archive permanente : les conversations supprimées côté source ne sont pas supprimées côté DCR.
- Le vrai `sessions.db` Devin Local peut atteindre plusieurs GB. Ne jamais l'indexer entièrement dans un test ordinaire.
- Les tests `real` doivent rester opt-in et bornés ; `tests/conftest.py` isole les sources réelles par défaut.
- `trajectory_search` était un outil Cascade legacy/EOL. Pour retrouver une conversation, utiliser le skill `dcr-conversation` ou le CLI `dcr`.
- Les workflows `.devin/workflows/` sont du legacy Cascade. Les procédures réutilisables doivent être des skills `.devin/skills/<name>/SKILL.md`.
- Le repo était autrefois référencé sous `/home/julien/Sources/devin-conversations-retriever` ; ce chemin est obsolète. Utiliser le chemin canonique ci-dessus.
