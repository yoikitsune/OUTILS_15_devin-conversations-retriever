---
trigger: model_decision
description: Quand Cascade implemente un module dans src/dcr/ ou modifie du code Python
---

<test_with_code>
Tout nouveau module implemente dans `src/dcr/` doit avoir son fichier de test correspondant dans `tests/` avant d'etre marque comme termine.

Les tests doivent couvrir au minimum :
- Un test nominal (cas normal qui doit reussir)
- Un test erreur (cas d'echec gere proprement)

Quand on MODIFIE un module existant :
1. Pendant l'iteration, lancer les tests cibles du module ou du comportement modifie.
2. Avant commit, lancer la suite deterministe complete `.venv/bin/pytest tests/ -v` — pas seulement le test du module modifie. Cette suite isole automatiquement les sources utilisateur reelles et skippe les tests marques `real`.
3. La lane reelle `.venv/bin/python -m pytest tests/ -v --run-real -m real` est opt-in : la lancer quand le changement touche specifiquement la lecture ou l'indexation des sources reelles, ou avant une release.

M8 (Tests) n'est pas un milestone separe. Les tests sont integres dans chaque milestone M2-M7.
Le milestone M8 est supprime — sa fonction est distribuee dans M2 a M7.
</test_with_code>
