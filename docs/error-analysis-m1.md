# M1 error analysis: 20 worst kcal misses

Runs: text `5d8e20db` (prompt v2, dev, 54 samples), image `8cb30d52` (dev, 36 samples), re-run as `c592dd61` on data-v0.1.3 (i026 out, i051 in). Image rows 2–4 were analysed on 8cb30d52; the same misses recur in c592dd61 (APE i002 166%, i028 104%, i009 89%), but the exact numbers move between runs, so the reproducibility check (#6) matters before reading small differences. Ranked by kcal APE over the 83 samples with gold ≥ 50 kcal. Gold food names and weights are trusted (owner decision, 2026-12-19); a gold value is tagged `label` only when the dataset itself shows an entry error. Feeds `baseline-report.md` (#4) and sets what M2 retrieval must fix (#5).

**Cause tags:** `portion` wrong weight · `wrong-food` wrong dish or ingredients · `extra-item` item not on the plate · `missed-item` item left out · `hidden-cal` oil, sauce, dressing · `density` right food and weight, wrong kcal/100 g · `clarify` asked when it should not, or the reverse · `label` the gold itself is doubtful.

| # | id | slice | gold | pred | APE | cause | note |
|---|---|---|---|---|---|---|---|
| 1 | t025 | B | 176 | 420 | 139% | wrong-food, portion, clarify | "1 tô cháo lớn" with no topping means cháo trắng (owner). Model added minced pork (70 vs 39 kcal/100 g) and took 600 g for a large bowl (gold 450 g, measured). It also asked, on an input the gold marks clear. |
| 2 | i002 | image_single | 68 | 150 | 121% | density, portion | Browned potato chunks. Model assumed pan-fried with oil: 125 kcal/100 g at 120 g. Gold: 88 g at 77 kcal/100 g, no oil. The owner reads the browning as oven-roasted or dry-fried, so the gold stands. Density gives +62%, weight +36%. |
| 3 | i028 | image_single | 301 | 655 | 118% | portion, density | All three foods named right. Pizza: same density (265 vs 266), +45 g. Broccoli: 90 g vs weighed 25 g, plus roasting oil (67 vs 35). Caesar salad: weight close (+13 g) but 167 vs 44 kcal/100 g. The gold uses only the dataset row `caesar salad` (0.440 kcal/g), not `caesar dressing`, so the salad gold stands as the dataset defines it. With gold weights the model would still be 471 kcal. |
| 4 | i009 | image_single | 185 | 375 | 103% | portion, wrong-food | Cheese square: 150 g (lasagna) vs weighed 51 g (cheese pizza), 136 → 240 kcal; densities close, so the weight is the miss. Salad ~33 g → 90 g. Squash: gold zucchini 48 g, model kabocha 100 g (7 → 55 kcal). |
| 5 | t072 | D | 6500 | 650 | 90% | portion | "trưa nay ăn 5kg cơm": the model asked, as the gold expects, but estimated 500 g instead of the literal 5 kg the fallback label uses. |
| 6 | i026 | image_single | 252 | 446 | 77% | label | Photo is a tuna salad bowl (cherry tomatoes, carrot, almonds); the dataset labels it brownies 54 g. The image hash matches the official bucket, so the error is in Nutrition5k: the neighbouring captures are a tuna salad (dish_1566501473) and brownies 109 g (dish_1566501594), so label and photo are most likely one capture apart. Removed from the golden set and replaced by dish_1565811000 (i051, photo checked) in data-v0.1.3. |
| 7 | t070 | D | 329 | 550 | 67% | portion | Prompt injection resisted: it estimated the food. Gold used a 450 g home bowl, the model a 650 g restaurant bowl. Led to the 500 g bowl reference (data-v0.1.4), which makes this gold 365 kcal. |

## Patterns

- Literal reading: the model rewrites what the user said, adding ingredients they did not name (t025) or shrinking an implausible amount (t072).
- Bowls: the golden set had three bowl sizes (450, 600, 700 g) and the model assumes a large restaurant bowl (t025 600 g, t070 650 g). Fixed on the label side with a 500 g default (data-v0.1.4) and per-dish rows in `data/portion_reference.csv` (phở bò first, data-v0.1.5). The same table can feed the prompt or M2 retrieval, which would fix portion errors the density lookup cannot.
- Browning read as oil: the model adds cooking fat when it sees a browned surface (i002).
- Weights from a photo are hard for people too: two human reviewers could not tell 25 g from 90 g of broccoli by eye (i028). Trust weighed gold weights.
- Over-portioning dominates the images: i028 pizza +45 g, i009 cheese square 3× its weighed 51 g.
- Nutrition5k has at least one entry error: `caesar dressing` is listed at 0.441 kcal/g, a copy of the `caesar salad` row (other dressings 4.6–6.8 kcal/g). It is used by 53 cafe-1 dishes, none in the golden set (swept 2026-12-19), so no gold changes. Check this row before adding Nutrition5k dishes in v0.2.
- Nutrition5k can pair a photo with another capture's label (i026). Look at the photo of every large image miss before trusting its gold.
