# .devin/AGENTS.md — Configuration Devin de DCR

> Ce fichier est chargé seulement quand l'agent travaille dans `.devin/**`. Le contexte projet général, les commandes et la structure du code sont dans le `AGENTS.md` racine.

## Inventory

### Rules

- `update-docs` (model_decision) — met à jour la documentation vivante en fin de milestone ou de session
- `definition-of-done` (model_decision) — critères avant de marquer un milestone comme terminé
- `test-with-code` (model_decision) — tests ciblés pendant l'itération, suite déterministe avant commit, lane réelle opt-in
- `git-commit-discipline` (model_decision) — validation utilisateur avant commit, tests avant commit, pas de commit en bloc
- `task-sequencing` (model_decision) — exécution séquentielle des phases multi-tâches avec validation avant la suite

### Skills

- `dcr-conversation` — retrouve et injecte du contexte depuis l'archive DCR
- `end-session` — protocole court de handoff en fin de session

### Mémoire devin-self-config

- `.devin/memory/devin-self-config/diagnostic-catalog.md` — erreurs de configuration déjà diagnostiquées dans ce projet
- `.devin/memory/devin-self-config/project-tooling.md` — outils, chemins et pièges spécifiques à ce projet

## Conventions pour les artifacts Devin

- Créer les nouveaux artifacts dans `.devin/`, jamais dans `.windsurf/`.
- Garder les rules courtes et préférer `model_decision` à `always_on` sauf garde-fou critique.
- Utiliser un skill pour les procédures multi-étapes ; les anciens workflows Cascade ne sont plus le format cible.
- Ne pas dupliquer dans `.devin/AGENTS.md` les commandes ou la structure déjà documentées dans le `AGENTS.md` racine.
- Mettre à jour cet inventaire quand une rule ou un skill est ajouté, renommé ou supprimé.
