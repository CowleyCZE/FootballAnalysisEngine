# TODO – opravy výzkumu a přesnosti predikcí Chance Ligy

## Ověřená zjištění z běhů 17. a 18. kola

- V databázi je 7 běhů z ranní série 17. kola (`20261205_023611_*`, zápasy 738, 739, 741–744 a 961) a 8 běhů 18. kola (`20261205_200735_*`, zápasy 745–752). Všech 15 končí `UNRESOLVED`, cyklus 3/3, se stejnou chybou: povinné profily `TEAM_PROFILE_HOME/AWAY` chybí a coverage je 0,60 < 0,80. Výsledky DB nepotvrzují, že v této sérii bylo 8 běhů 17. kola; případný osmý zápas dohledat podle původního zadání/logu.
- Všech 15 běhů má profily obou týmů jako `NO_RESULT` v původní úloze i v obou opravných cyklech. Všech 15 statistik doběhlo `SUCCESS`. V 18. kole se podařil 1 z 8 úkolů `HEAD_TO_HEAD`, ostatní výzkumné domény byly převážně `NO_RESULT`.
- U 18. kola výsledky SearXNG v logu většinou vracely HTTP 200. Diagnostika profilových úloh zaznamenává vyřazení výsledků filtrem pro nedostatečnou shodu týmu/soutěže a uvádí nesouvisející příklady. To podporuje podezření na slabou relevanci výsledků, ale příčina není jen „SearXNG“: je nutné oddělit kvalitu dotazu, výstup enginů, filtrování, výběr zdroje, crawl a extrakci důkazů. U 17. kola máme potvrzenou shodu stavů v DB; z logu samotného nelze určit, která z těchto vrstev selhala u každé úlohy.
- Coverage je blokováno profily, které zůstávají povinné. `NO_RESULT` z absencí je v politice akceptován, profilů nikoli. Opakování v cyklech 1 a 2 nepomohlo, takže slepé opakování stejné strategie nemá smysl. `UNRESOLVED` je v tomto nastavení očekávaný výsledek, ne chyba samotného přechodu stavů.
- Predikce pro zápas #745 obsahuje 20 historických utkání pro každý tým, 17 historických xG zápasů na tým a 712 zápasů pro výpočet ligového průměru. To dokládá použité množství řádků, ne jejich správnost ani predikční kvalitu. Ve faktorech jsou také nulové vzorky pro některé pokročilé metriky (např. npxG a game-state xG); pokrytí je tedy nerovnoměrné. Přesnost vyžaduje audit zdrojů, cutoffů, duplicit a zpětné vyhodnocení.
- U #745 je uložený tip skóre `2:1`, zatímco nejpravděpodobnější přesné skóre modelu je `1:1` (`tip_is_modal_score=false`). Obě informace se nesmí v reportu zaměňovat: „tip skóre“ zřejmě vybírá skóre odpovídající nejpravděpodobnějšímu výsledku 1X2, nikoli nutně nejvyšší pravděpodobnosti přesného skóre.
- Původní údaj „SUCCESS: 24, FAILED: 2“ nelze z logů samotných použít jako míru kvality nebo pokrytí. Report musí uvést, jaké typy jobů a běhů sčítá; úspěšný technický job může obsahovat research `NO_RESULT`.

## Průběh opravy

- [x] Opravena identitní kontrola jednoteamového vyhledávání: profilové úlohy posílají `team=...`, ale původní práh identity se pro tento tvar volání vůbec neuplatňoval a následná doslovná kontrola neuměla spolehlivě aliasy/diakritiku. Nyní se pro `team=...` použije práh 0,30 a aliasové ověření v obou kontrolních krocích.
- [x] Vyhledávací identita, relevance a finální kontrola zmínky používají nakonfigurované aliasy a porovnání bez diakritiky; ochrana proti rezervním týmům zůstala zachována i po normalizaci.
- [x] Predikce nyní vrací modální přesné skóre, pravděpodobnost modálního skóre a pravděpodobnost skóre tipu samostatně; klíčové hodnoty jsou rovněž v `factors`, které se ukládají do `factors_json`.
- [x] Cílené testy search identity, rezervních týmů, relevance, výběru skóre a integrace prediktoru: 24 prošlo.
- [ ] Zbývá ověřit opravu živým výzkumným během; unit testy nepotvrzují výsledek SearXNG/crawleru v produkčním prostředí.
- [ ] Pravděpodobnosti zůstávají bez kalibrace, dokud nebude vytvořen a ověřen `config/calibration_params.json`; kód umí použít kalibrátor, ale validní kalibrační artefakt zatím chybí.
- Backtest lokální DB (647 zápasů Chance Ligy, cut-off-safe historie, výchozí parametry `v7`, report do `/tmp`): přesnost 1X2 52,2 % vs. baseline „vždy domácí“ 45,6 %, Brier 0,60073 vs. klimatologický 0,64136 (skill 0,06335), přesné skóre 11,1 %, MAE gólů 0,978. Živé vyhodnocení má jen 9 predikcí (Brier 0,5685), pro závěry je to zatím malý vzorek. Tento běh nevyhodnotil tuned konfiguraci ani kalibraci a sám nedokazuje stabilní budoucí výkon.
- Jednorázový živý dotaz přes lokální SearXNG (5. 12. 2026) vrátil 0 výsledků; další zkušební dotaz uvedl `duckduckgo: timeout` a `yahoo: HTTP error`. To je aktuální důkaz dílčí nedostupnosti enginů, nikoli důkaz, že všechny výsledky v bězích 17/18 selhaly ze stejného důvodu. Plný worker nebyl spuštěn.

## Priorita P0 – odstranit systémové slepé místo research

- [ ] **Sledovat průchod každého výsledku všemi vrstvami.** Pro každou research úlohu zaznamenat počty surových výsledků SearXNG, unikátních URL, výsledků po bloklistech, po identitním/relevančním filtru, vybraných zdrojů, úspěšných stažení, parsovaných dokumentů, ověřených claimů a konečný důvod `NO_RESULT`. Uchovávat i vzorky vyřazených položek a důvod, aby šlo oddělit šum enginu od falešného zamítnutí filtrem.
- [ ] **Ověřit skutečnou příčinu u profilů 17. i 18. kola.** Z databáze vytáhnout `result_json`/`error_text` pro původní a opravné úlohy všech 15 běhů; sumarizovat, zda selhal dotaz, identita klubu, cutoff/datum, selector, crawl nebo extrakce claimů. U 17. kola neodvozovat konkrétní důvod pouze z několika chyb 403/timeout v logu.
- [x] **Opravit týmovou identitu konzistentně napříč search a research.** Search identity, relevance i finální ověření zmínky používají aliasové skupiny z `team_aliases.yaml` a normalizaci diakritiky. Přidány cílené případy pro Mladou Boleslav i odmítnutí samotného „Praha“; plné pokrytí všech týmů soutěže je stále součástí ověření.
- [ ] **Upravit dotazy a pořadí vyhledávání podle domény.** Týmový profil hledat přes klubový název + české výrazy pro zprávy, formu, soupisku a zdroje; pro absenci hledat samostatně zprávy konkrétního týmu. Ověřit šablony v `config/research_queries.yaml`, strategie v `config/research_strategy.yaml`, povolené zdroje a maximální počet dotazů. Odpověď HTTP 200 neznamená relevantní výsledek.
- [ ] **Zlepšit zdroje a jejich výběr.** Zkontrolovat `SourceRegistry`, `SourceSelector` a strategii domén: klubové weby, soutěž, FAČR a zavedená česká sportovní média mají být dohledatelné a správně hodnocené. Vysoká relevance URL/domény nesmí nahradit ověření, že dokument skutečně pojednává o daném týmu a události.
- [ ] **Změnit strategii opravy místo opakování totožného dotazu.** Retry po nulovém profilu musí zaznamenat důvod a zvolit alternativní dotaz, engine nebo důvěryhodný zdroj. Po vyčerpání variant skončit s přesnou diagnostikou. Zachovat přísné pravidlo: profil bez ověřených důkazů nesmí být označen jako úspěšný.
- [ ] **Rozlišit obsahový `NO_RESULT` od technického selhání.** V API, logu a souhrnu rozlišit: prázdné výsledky, vyřazení všech výsledků filtrem, nedostupné zdroje (403/timeout), chyba parsování, nedostatek ověřitelných claimů a platný negativní výsledek. Dva `FAILED` joby z běhů 18. kola mají být v reportu dohledatelné s přesnou příčinou.

## Priorita P1 – zvýšit kvalitu vstupů do predikčního modelu

- [ ] **Auditovat historická data použitá pro model.** U každého zdrojového zápasu ověřit správné týmové ID/alias, soutěž, sezonu, skóre, domácí/venkovní stranu, datum a duplicity. Zajistit, aby odložené či chybné zápasy nebyly použity, a aby každé datum bylo porovnáno s `data_cutoff_at` i výkopem predikovaného zápasu.
- [ ] **Ověřit xG pokrytí i původ.** Vypočítat pokrytí zvlášť pro týmy, domácí/venkovní zápasy a sezony; ověřit definici xG, poskytovatele, chybějící hodnoty a duplicity. Chybějící xG nesmí být nahrazeno nulou ani kombinováno s hodnotami jiné definice bez normalizace. Zobrazit vzorek i zdroj každé metriky.
- [ ] **Prověřit možné zkreslení kombinace gólů a xG.** Model míchá pozorované góly s xG, když jsou oba dostupné. Zpětně porovnat variantu pouze góly, pouze xG a jejich kombinaci na stejných zápasech; váhu xG stanovit podle časově oddělených validačních dat, ne intuicí ani na budoucích výsledcích.
- [ ] **Zpřístupnit nejistotu a kvalitu vzorku.** K predikci připojit počet minulých zápasů, stáří a sezonní rozložení vzorku, xG pokrytí, použitý prior, případ `prior_only`, chybějící metriky a rozpětí nejistoty. Malý nebo nekvalitní vzorek má snižovat deklarovanou jistotu, ne pouze doplnit bodovou predikci.
- [ ] **Oddělit přesné skóre od tipu 1X2.** V API/UI zobrazit zvlášť (a) modální přesné skóre s jeho pravděpodobností a (b) případný reprezentativní tip skóre slučitelný s nejpravděpodobnějším výsledkem 1X2. U obou uvést význam; nerozporovat je jako jednu hodnotu.
- [ ] **Kalibrovat pravděpodobnosti 1X2.** Měřit Brier score, log loss a kalibrační křivky pro domácí výhru/remízu/hosty. Pokud se použije kalibrace (např. temperature scaling nebo multinomická logistická kalibrace), trénovat ji výhradně na minulých out-of-sample predikcích a verzovat ji spolu s modelem.
- [ ] **Backtestovat časovou řadou bez úniku budoucnosti.** Pro každé historické kolo vytvářet predikci pouze z dat známých před tehdejším cutoffem. Použít rolling/expanding origin validaci, oddělit vývojovou a závěrečnou testovací periodu a zahrnout všechny zápasy včetně odložených. Porovnat model s jednoduchým ligovým baseline a dostupným kurzovým baseline; uvádět intervaly nejistoty a výkon po sezonách/týmech.
- [ ] **Ladit parametry pouze mimo testovací období.** Ověřit původ `poisson-dc-context-v7+tuned` a parametry uložené v `factors_json`. Optimalizovat podle předem zvolených pravděpodobnostních metrik na validačních datech, hlídat přeučení a reportovat výsledek na nedotčené testovací periodě. Každou změnu parametrů verzovat a zachovat reprodukovatelnost.
- [ ] **Vyhodnocovat i výnos/tip skóre odděleně od pravděpodobností.** Pokud se používá pro sázení, simulovat strategii proti historickým kurzům včetně marže a časové dostupnosti kurzů; samotná přesnost vítěze ani modal score nedokazuje ziskovost. Výnos neoptimalizovat na závěrečném testu.

## Priorita P2 – reportování a provoz

- [ ] **Zpřesnit souhrn běhu.** Uvést počet zápasů, běhů, jobů podle typu a statusu, výzkumných úloh podle domény a konečného výsledku, coverage povinných domén a důvody `UNRESOLVED`. Nikdy neslévat počty za úlohy a zápasy do jediného čísla bez jmenovatele.
- [ ] **Zobrazovat stav predikce nezávisle na stavu research pipeline.** Predikce v běhu `UNRESOLVED` může být spočítána, ale report ji musí označit podle dostupných důkazů a datové kvality. Neoznačovat ji jako „kompletně dokončenou analýzu“.
- [ ] **Prověřit řízení zátěže SearXNG a crawleru.** Měřit chyby/latenci podle enginu a domény. U 403 respektovat přístup webu; nedostupný zdroj přeskočit a zkusit jiný povolený zdroj. Retry s backoffem použít jen pro dočasné chyby, ne jako obcházení 403.
- [ ] **Rozhodnout o povinnosti týmových profilů jako produktové politice.** Pokud jsou kritické, zachovat `UNRESOLVED` a opravit získávání důkazů. Pokud mají být nepovinné, zavést samostatný stav „predikce dokončena s omezeným research“ a explicitní minimální požadavky na statistická data; nepřeznačovat `NO_RESULT` jako úspěch.

## Kritéria přijetí změn

- [ ] Rozšířit regresní testy na všechny týmy Chance Ligy, e-shopy, cizí kluby, rezervní týmy a diagnostiku každého mezikroku (aktuálně pokryty cílené jednoteamové a rezervní případy).
- [ ] Integrační běh na vzorku zápasů vytvoří ověřené profily nebo skončí s přesným důvodem po vyčerpání odlišných fallbacků; žádné falešné „SUCCESS“ bez důkazů.
- [ ] DB běhy 17. a 18. kola jsou porovnány s logy; nejasný osmý běh 17. kola je dohledán, nebo je reportováno, proč v DB chybí.
- [ ] Backtest je reprodukovatelný, bez budoucích dat a s baseline; výsledky jsou uvedeny pro nedotčené testovací období podle log loss/Brier score a kalibrace.
- [ ] Report predikce odliší nejpravděpodobnější přesné skóre od případného doporučeného tip skóre a uvede vzorek, cutoff, xG pokrytí a nejistotu.
