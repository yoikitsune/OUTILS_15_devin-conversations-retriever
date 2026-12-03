# ADR-0014 : Pagination serveur et contrat sync explicite dans `dcr serve`

> Date : 2026-12-03 | Statut : Accepted
>
> Accepté le 2026-12-03 (arbitrages tranchés par l'utilisateur dans le brief
> « pagination et filtres côté serveur »).
>
> **Cycle de vie** (voir ADR-0009) :
> - `Accepted` : validé par l'utilisateur, actif, immuable. La décision est suivie par le code.
>
> **Règle** : une ADR `Accepted` ne se modifie pas en place — on crée une nouvelle ADR qui la supersede.
> Cette ADR **supersede partiellement ADR-0010** pour la navigation, le filtrage et le
> déclenchement de sync de `dcr serve`.

## Contexte

ADR-0010 a été conçue quand l'archive tenait dans un lot unique de 500
conversations. En décembre 2026, l'archive réelle dépasse ce lot : plus de
1 000 conversations et plus de 600 000 steps. `dcr serve` chargeait au plus
500 rows puis appliquait les filtres type/projet/origine dans le DOM. Une
partie de l'archive était donc invisible, et un filtre client ne pouvait pas
faire réapparaître une row absente du lot initial.

Les mesures sur la base réelle ont aussi montré que la lecture paginée est
peu coûteuse alors que `sync()` scanne les sources et coûte plusieurs
centaines de millisecondes. Le couplage initial (« chaque `GET /` ou appel
API déclenche une sync ») taxait donc la navigation sans améliorer la
fraîcheur des données de façon proportionnée.

## Decision

### D1 — Accès paginé déterministe

`Indexer` expose une primitive dédiée :

```python
list_conversations_page(limit, offset, project=None, kind=None, origin=None)
# -> {"rows": [...], "total": <total filtré>}
```

L'ordre est `created_at DESC, id DESC`. Le tie-breaker `id DESC` est
obligatoire : des doublons réels de `created_at` existent dans l'archive ;
sans lui, une boundary de page peut perdre ou dupliquer des rows.

`Indexer.list_conversations()` reste inchangée dans sa signature et son
contrat : la CLI, pack/unpack et les tests historiques en dépendent.

Les conversations `imported=1` sont incluses dans `rows`, `total` et les
options de filtres : elles font partie de l'archive permanente même si la
sync les ignore déjà.

### D2 — API paginée et validée

`GET /api/conversations` renvoie :

```json
{
  "rows": [],
  "total": 0,
  "limit": 100,
  "offset": 0,
  "page": 1,
  "filters": {"project": "...", "kind": "...", "origin": "..."},
  "options": {"project": [], "kind": [], "origin": []},
  "sync_info": {"new": 0, "updated": 0, "unchanged": 0, "archived": 0, "failed": 0},
  "sync_performed": false,
  "generated_at": "..."
}
```

`conversations` est conservé comme alias transitoire de `rows` pour les
consommateurs historiques, mais les nouveaux consommateurs utilisent `rows`.

Validation :

- `limit` entier strictement positif ; défaut 100 ; maximum documenté 200.
  Les valeurs au-dessus du maximum sont clamées explicitement à 200.
- `offset` entier ≥ 0 ; `page` entier ≥ 1 ; `page` et `offset` sont
  mutuellement exclusifs.
- Valeurs invalides → HTTP 400.
- Pas de mode implicite « `limit=0` retourne tout ».

### D3 — Options de filtres contextuelles

Les options d'un select sont calculées sur l'archive filtrée par les
**autres** filtres actifs, pas sur la page courante. Pour calculer les
options d'une dimension, son propre filtre est ignoré afin que l'utilisateur
puisse changer de valeur.

### D4 — État de navigation dans l'URL

`GET /` honore `page`, `project`, `kind` et `origin` (plus `limit` pour les
usages explicites). La navigation pagination/filtres met l'URL à jour via
`history.pushState`, de sorte qu'un reload ou un partage d'URL restaure le
même état.

Le tri par clic reste côté client et **limité à la page courante**. L'UI le
libelle explicitement (« Tri par clic : cette page seulement ») pour éviter
de le présenter comme un tri global. Le bloc de statistiques
Conversations/Steps/Rounds/Projects est supprimé : il affichait des chiffres
de page déguisés en chiffres globaux.

### D5 — Contrat sync explicite

Le contrat devient :

1. **startup** : une sync, sauf `--no-sync` ;
2. **`GET /`** : aucune sync ;
3. **navigation pagination/filtres** : aucune sync ;
4. **bouton Refresh** : une sync explicite puis rechargement de la page et
   des filtres courants ;
5. **pas de double sync** startup + premier `GET /`.

En conséquence, `/api/conversations` passe à **no-sync par défaut**. Le
bouton Refresh appelle explicitement `/api/conversations?sync=1`. Les syncs
explicites restent sérialisées par le lock du serveur ; les lectures de
navigation ne prennent pas ce lock.

## Conséquences

**Positives** :

- Toute l'archive est navigable, au-delà de l'ancien plafond de 500 rows.
- Les filtres agissent sur l'archive complète, pas sur le lot visible.
- La navigation reste rapide parce qu'elle ne paie plus le coût des scans de
  sync.
- Le partage/reload d'URL est cohérent.
- Les doublons `created_at` ne cassent plus les boundaries de page.

**Négatives** :

- Le tri par clic n'est plus qu'un tri local de page ; il ne peut pas trier
  toute l'archive. C'est assumé et signalé dans l'UI.
- L'API change de forme (`rows`/`total`/`options`) et de comportement sync ;
  l'alias `conversations` réduit mais n'élimine pas totalement le risque de
  casse pour un consommateur externe.
- Les options contextuelles nécessitent des scans compacts de métadonnées
  sur l'archive filtrée. Ce coût reste très inférieur à une sync sur la
  taille actuelle de l'archive.

**Reste hors scope** :

- `dcr html` n'est pas investi dans ce chantier. Sa dépréciation ou
  suppression éventuelle est un sujet séparé.
- La colonne Statut continue de venir des `runs/*/run.json`, pas de SQLite ;
  elle ne participe ni au tri ni au filtrage serveur.

## Alternatives considérées

1. **Augmenter simplement la limite de 500** — rejeté : ne fait que déplacer
   le plafond et conserve des filtres faux sur une archive partielle.
2. **Tri global côté serveur sur toutes les colonnes** — rejeté pour ce
   chantier : coût et surface supplémentaires, alors que le besoin principal
   était l'exhaustivité et la navigation.
3. **Sync automatique à chaque reload** — rejeté : mesures dominées par les
   scans internes de sync, sans bénéfice proportionné pendant la navigation.
4. **Keyset pagination plutôt qu'offset** — possible évolution, mais l'ordre
   déterministe `created_at,id` rend déjà l'offset correct pour la taille
   actuelle de l'archive.

## References

- ADR-0010 : serveur HTTP local initial (`dcr serve`)
- Brief de consultation `2026-12-03-141255` — pagination et filtres côté
  serveur
- Mesures utilisateur : 1 031 conversations, 607 020 steps, 4,9 GiB ;
  requête page/count < 1 ms, scans internes de sync ~435 ms + ~578 ms
