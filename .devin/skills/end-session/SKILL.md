---
name: end-session
description: Close a work session on this project by updating progress.md, documentation indexes, and handoff notes. Use when the user says "fin de session", "handoff", or asks to prepare the next session.
triggers:
  - user
  - model
---

# End Session — handoff structuré

Utiliser ce skill en fin de session, ou quand l'utilisateur demande un handoff. Ne pas mettre à jour toute la documentation par réflexe : ne modifier que ce qui reflète un changement réel.

## Procédure

1. Mettre à jour `progress.md` :
   - `Last updated` et phase courante ;
   - statuts des milestones ou chantiers réellement modifiés ;
   - section `AI Handoff Notes` avec l'état exact pour la prochaine session.

2. Si l'architecture, le schéma ou les modules ont changé, mettre à jour `docs/architecture.md`.

3. Si des fichiers ou modules ont été ajoutés/supprimés, mettre à jour `docs/index.md` et la Documentation Map.

4. Si la structure réelle du projet a changé, vérifier que le `AGENTS.md` racine reste exact. Ne pas dupliquer ce contenu dans `.devin/AGENTS.md`.

5. Si une décision architecturale significative a été prise, créer ou mettre à jour un ADR dans `docs/decisions/`.

6. Présenter le diff ou le résumé des changements à l'utilisateur. Ne jamais committer sans validation explicite.

7. Terminer par un résumé en trois lignes : fait, reste à faire, points de vigilance.
