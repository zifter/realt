# Исследование: как лидеры собирают данные и что доступно на Кипре

Проверено 22 декабря 2026 года, список кандидатов — 23 декабря. Пометка **[страница]** — прочитали сам
первоисточник, **[поиск]** — сайт не пустил программу или сведения взяты из поисковой выдачи, поэтому утверждение
слабее.

## Главное

1. Крупные порталы не собирают чужие сайты: агентства сами передают им объявления через фид или API.
2. Рядом с оценкой цены лидеры показывают уверенность и ошибку. Мы делаем так же, но проще и с объяснением.
3. Дубли — известная проблема, искажающая картину предложения. Их нужно находить до расчёта медиан.
4. На Кипре открыты для программ доска Offer.com.cy и несколько агентств. Bazaraki программу блокирует.
5. Сайты агентств во многом повторяют Offer: у Cyprus Domus нам уже известны 92 карточки из 108, у DemPro 45 из 51.
   Больше всего нового у Sunshine Luxury Villas, примерно поровну в Пафосе и Лимассоле.

## Как это устроено у лидеров

| Площадка | Откуда данные | Что берём себе |
|---|---|---|
| Rightmove | ПО агентов само создаёт, меняет и удаляет объявления через [API и файлы](https://www.rightmove.co.uk/adf.html); сбор с сайта запрещён **[страница]** | Явное снятие вместо догадок: объявление снято, только если так ответил источник |
| Zillow | [Zestimate](https://www.zillow.com/z/zestimate): модель на данных о сделках, налогах и объявлениях, публикует медианную ошибку **[поиск]** | Публикуем собственную ошибку на отложенных данных |
| Zoopla | [Оценка с уровнем уверенности](https://help.zoopla.co.uk/hc/en-gb/articles/360006701777) **[поиск]** | Уровень уверенности и отказ от оценки при малой выборке |
| Idealista | [Объединяет дубли](https://onlinemarketplaces.com/articles/idealista-launches-new-tool-to-help-organize-duplicate-listings), [индекс — сглаженные медианы без выбросов](https://www.idealista.com/uk/data/estudios-de-mercado/informe-mensual-del-mercado-residencial-espana-octubre-2026-1/) **[поиск]** | Медианы вместо средних, выбросы отдельно |
| Onliner | [Карта](https://r.onliner.by/pk/) с фильтрами сбоку и поиском при перемещении; порядок выдачи частично платный **[страница]** | Карта рядом со списком и мгновенные фильтры; платного порядка нет |
| Realt.by | Страница [статистики](https://realt.by/statistics/) не открылась (HTTP 503), выводов не делаем | — |
| Bazaraki | Объявления размещают частные лица и агентства; программе отвечает отказом **[страница]** | Только законный путь, см. ниже |

Исследование итальянского рынка [Loberto, Luciani, Pangallo](https://arxiv.org/abs/2004.02706) **[страница]**: одно жильё
часто представлено несколькими объявлениями, это искажает объём и состав предложения; после очистки цены предложения
дают полезную информацию о рынке. Отсюда наш порядок: сначала склейка, потом расчёты.

## Источники на Кипре

Для каждого проверены robots.txt и условия использования. Действующий список с причинами — в
`src/realt/sources/registry.py`, он же показан на сайте.

### Подключены

| Источник | Почему можно | Способ |
|---|---|---|
| Offer.com.cy | robots.txt разрешает весь сайт, запрета на сбор в условиях нет | HTML и JSON-LD |
| Kadis Estates | robots.txt разрешает, `Content-Signal: search=yes` | каталог сайта, JSON-ответ |
| Vivo Realty | robots.txt прямо разрешает адрес, через который сайт отдаёт каталог | то же |
| Option Estates | robots.txt разрешает, данные — для личного некоммерческого подбора | то же |
| Purple International | robots.txt и условий использования нет | каталог сайта |
| FOX Realty | условия разрешают только личное использование | собираем для себя, на сайт не выводим |
| Sunshine Luxury Villas | robots.txt ничего не запрещает, условий с запретом сбора нет | каталог сайта, HTML |
| Cyprus Domus | robots.txt ничего не запрещает, страница условий — пустая заготовка | каталог сайта, JSON-ответ |
| Cyprus Properties | robots.txt нет, в условиях только общая оговорка об авторских правах | каталог сайта, JSON-ответ |
| Olugio | robots.txt разрешает, условия — только личное некоммерческое использование | собираем для себя, на сайт не выводим |
| Telegram: Cyprus_Prop | публичная группа, продажа и аренда вперемешку | чтение, только факты и ссылка |
| Telegram: arenda_cy | публичная группа, почти вся лента — аренда и поиск жилья, продажа редка | то же |

### Не подключены

| Источник | Причина | Законная замена |
|---|---|---|
| Buy Cyprus | ждём разрешения | — |
| Bazaraki | Cloudflare отвечает 403, robots.txt закрывает API и фильтры | письма по сохранённому поиску: их включает владелец аккаунта |
| BuySell, Zyprus | отказ 403 или проверка на бота | — |
| home.cy | капча, условия запрещают сбор | — |
| INDEX.cy, Delfi | условия запрещают автоматический сбор или копирование объявлений | — |
| Gordian | условия запрещают хранить данные и ставить ссылки | — |
| Altamira, Realting, DOM.com.cy | только личный просмотр или письменное согласие | запросить согласие |
| Leptos | страница условий отвечает 403, проверить условия нельзя | — |

Блокировки мы не обходим и имя программы ради прохода не меняем.

## Кандидаты, 23 декабря 2026

Проверили больше 80 сайтов: robots.txt, условия, ответ нашей программе с её настоящим именем и несколько страниц
каталога. «В диапазоне» — квартиры и дома за 200–450 тыс. € в Пафосе и Лимассоле. «Уже есть» — сколько
карточек из выборки нашлось в нашей базе по цене, спальням, площади и месту. Выборка — несколько страниц каталога и 12
случайных карточек, поэтому ожидаемый прирост — грубая оценка. Точно его покажет первый обход. «Поля» — у скольких из
этих 12 карточек поле заполнено.

### Подключаем

| Кандидат | robots.txt и условия | В диапазоне | Поля | Уже есть | Ожидаем новых |
|---|---|---|---|---|---|
| [Sunshine Luxury Villas](https://www.sunshineluxuryvillas.com), пока только сбор | запретов нет, карта сайта указана; условий использования нет | Пафос 665, Лимассол 918 | точка и площадь 12, НДС 11, состояние 10, этаж 9, год 2 | 37 из 68 | 500–700 |
| [Cyprus Domus](https://cyprusdomus.com), пока только сбор | запретов нет; [условия](https://cyprusdomus.com/terms-and-conditions/) — «Lorem ipsum» | Лимассол 1692, Пафос 1 | точка, площадь, НДС и состояние 12, этаж 5, года нет | 92 из 108 | 150–350 |
| [Cyprus Properties](https://www.cyprusproperties.com.cy) | robots.txt нет; [условия](https://www.cyprusproperties.com.cy/terms-conditions): «The Service is protected by copyright», запрета сбора нет | Пафос 125, Лимассол 81 | точка и площадь 12, состояние 9, год 6, НДС 5 | 20 из 31 | 60–110, в основном Пафос |
| [Buy Cyprus](https://www.buycyprus.com), выключен: ждём разрешения | запретов нет; [условия](https://www.buycyprus.com/content/terms-and-conditions): «for consumers personal, non-commercial use» | около 260 | точка и НДС 11, состояние 10, площадь 7, год 6 | 58 из 103 | 90–120 |
| [Olugio](https://www.olugio.com), только для расчётов | закрыта смена валюты; [условия](https://www.olugio.com/content/terms-and-conditions) те же | около 280 | точка и состояние 12, площадь 11, НДС 7, год 3 | 56 из 82 | 40–70 |

Названия комплекса отдельным полем не даёт никто, оно бывает только в описании.

Первый полный обход ведущий запускает вручную. Время считали по измеренным 3–4 секундам на запрос, у каталога Cyprus
Domus — 7 секунд.

| Источник | Страниц каталога: целевые + соседние цены | Карточек | Запросов всего | Время |
|---|---|---|---|---|
| Sunshine Luxury Villas | 107 + 75 | 1583 + 1045 | 2810 | около 2 ч 40 мин |
| Cyprus Domus | 37 + 24 | 1693 + 1078 | 2840 | около 2 ч 30 мин |
| Cyprus Properties | 19 + 20 | 206 + 187 | 430 | 25 мин |
| Olugio | 14 + 10 | около 480 | 500 | 30 мин |

На деле каждая карточка Sunshine и Cyprus Domus стоила двух запросов: ссылка в каталоге без косой черты в конце, и сайт
отвечал переадресацией. То же было у Kadis, Vivo и Option. Теперь адрес сразу полный.

Дальше Cyprus Domus обходится в каждый прогон, это около 45 запросов, остальные — раз в сутки: 107, 19 и 14 страниц.

Buy Cyprus не обходим, пока ждём разрешения: адаптер и тесты есть, но источник выключен в паспорте (`status="manual"`).

### Открыты, но подключать незачем

Все отвечают программе обычной страницей.

| Кандидат | robots.txt и условия | Что внутри | Почему нет |
|---|---|---|---|
| [Sunseakers](https://www.sunseakerscyprus.com) | закрыта смена валюты; [условия](https://www.sunseakerscyprus.com/content/terms-and-conditions): «Reproduction is prohibited» | около 100 непроданных в Пафосе, точка, год у половины | новых около 35, показывать нельзя, у 8 из 12 площадь только вместе с верандой. Движок тот же, что у Olugio: с разрешением подключается одной записью |
| [DemPro](https://www.dempro.com.cy) | то же; [условия](https://www.dempro.com.cy/content/terms-and-conditions): «personal, non-commercial use» | 1204 объекта | 45 из 51 уже пришли через Offer |
| [Property Canvas](https://www.property-canvas.com) | запретов нет; [оговорка](https://www.property-canvas.com/content/disclaimer): «personal, non-commercial use» | 19 страниц по 24 объекта всех типов, Пафос | только для расчётов, пересечение не считали |
| [KAZO](https://www.kazo.com.cy) | robots.txt нет; [условия](https://www.kazo.com.cy/terms-of-use): «must not be used for distribution» | Лимассол | каталог агентства уже на Offer |
| [Cyppro](https://www.cyppro.com) | `search=yes, use=reference` | Лимассол | уже на Offer |
| [P.N. Nicolaou](https://www.propertiescy.com) | закрыт один служебный раздел | Лимассол | уже на Offer |
| [Property Fate](https://www.propertyfate.com) | закрыт `/wp-admin/`, условий нет | 67 в диапазоне | уже на Offer |
| [Chris Michael](https://chris-michael.com.cy) | закрыты служебные разделы; [условия](https://chris-michael.com.cy/terms-of-user/) — про личные данные | около 900 квартир Лимассола; точка, год, энергокласс | вся выборка, 4 из 4, уже есть; по 6 карточек на страницу |
| [Aristo](https://www.aristodevelopers.com) | запретов нет; [условия](https://www.aristodevelopers.com/terms-conditions): «Reproduction is prohibited» | застройщик, точка есть | большая часть из 1411 страниц — проданные |
| [Pafilia](https://www.pafilia.com) | закрыты служебные разделы | 27 проектов, часть в Афинах | от 565 тыс. € |
| [Stasis](https://www.stasisestates.com) | закрыты служебные разделы | 12 домов | от 475 тыс. € |
| [Pouros](https://www.pourosdevelopments.com) | закрыты только загрузки | около 18 объектов | слишком мало |
| [Karma](https://www.karmadevelopers.com) | закрыты ленты | 50 страниц проектов | проекты, а не квартиры |
| [Medousa](https://www.medousadevelopers.com) | закрыты страницы с условиями | 44 проекта | условия программе читать нельзя |
| [Korantina](https://www.korantinahomes.com), [BBF](https://www.bbf.com), [Interlink](https://www.interlinkdevelopers.com), [Garpozis](https://www.garpozisdevelopments.com), [Domenica](https://www.domenicagroup.com), [Imperio](https://www.imperioproperties.com) | запретов для каталога нет, у BBF закрыт `/api` | проекты застройщиков | нет цен отдельных квартир |
| [Xenios](https://xeniosconstructions.com) | запретов нет | 1 объект | слишком мало |
| [PropertyOfCyprus](https://www.propertyofcyprus.com) | закрыта часть разделов | небольшой каталог Пафоса | все объекты есть на Cyprus101, а тот сбор запрещает |
| [Buy Cyprus Property](https://www.buycyprusproperty.com) | закрыты служебные разделы; [условия](https://www.buycyprusproperty.com/terms-and-conditions/) запрещают коммерческое использование | 94 страницы на весь Кипр | слишком мало |
| [Sweet Home](https://www.sweethomeestates.com), [Mayfair](https://www.mayfaircyprus.com), [Realty Connect](https://www.realtyconnect.cy) | запретов нет, у Mayfair — личное использование | Фамагуста и Ларнака | не наши округа |
| [Cyprus Resales Group](https://www.cyprusresaleproperties.com) | закрыты служебные разделы, условий нет | Пафос | точное место только после входа |

Telegram: у каналов `limassol_realty` (73 подписчика, 8 сообщений), `kipr_nedvijimost` (156, последнее сообщение в
августе, аренда), `prianproperty` (352, реклама портала) и `cyprusrealty` (1) собирать нечего.

### Каталог рисует скрипт

| Кандидат | robots.txt и условия | Почему отложили |
|---|---|---|
| [Unique Cyprus Homes](https://uniquecyprushomes.com) | запретов нет; [условия](https://uniquecyprushomes.com/terms-and-conditions/): материалы «protected by copyright», запрета сбора нет | список отдаётся только POST-запросом формы, наш сборщик так не умеет. Пафос, следующий по полезности |
| [Elio Realty](https://eliorealty.com) | закрыт `/wp-admin/`, условий нет | то же |
| [SVA Estates](https://www.svaestates.com.cy) | запретов нет, страницу условий не нашли | список подгружается скриптом |
| [RE/MAX](https://www.remax.com.cy), [KW Cyprus](https://kwcyprus.com) | у RE/MAX закрыты служебные разделы, у KW запретов нет | программа получает пустую страницу |

### Нужно разрешение

| Кандидат | Что в условиях |
|---|---|
| [G&P Lazarou](https://www.gplazarou.com/terms-of-use-and-disclaimer) | без согласия запрещены «automated collection, extraction or copying of Website data by any technical means» |
| [Cyprus101](https://cyprus101.com/terms-and-conditions-paphos-estate-agent/) | «You must not conduct any systematic or automated data collection activities» без письменного согласия |
| [Cyprus Sotheby's](https://www.cyprus-sothebysrealty.com/main/terms-of-use) | «You must not: copy, scrape, or systematically extract property listings» |
| [Antonios Constantinou](https://www.antoniosconstantinou.com/terms-and-conditions/) | запрещены «screen scraping» и ссылки без разрешения |
| [Property Gallery](https://www.cypruspropertygallery.com/terms-of-use-en) | запрещены «screen scraping», «database scraping» и хранение данных |
| [SunPaphos](https://sunpaphos.com/terms) | запрещены «automated scraping, crawling or bulk downloading beyond ordinary search-engine indexing» |
| [Cyprus VIP Estates](https://cyprusvipestates.com/terms-and-conditions) | «Reproduction, distribution or any other use beyond what copyright law permits requires our prior written consent» |
| [Galaxia](https://galaxiaestates.com/terms-conditions/) | «You may not link to any page of this site without our prior written consent» |
| [estates.com.cy](https://estates.com.cy/terms-and-conditions/) | «You may not copy, reuse, or redistribute any content without prior written consent» |
| [DevelopersCyprus](https://www.developerscyprus.com/terms/) | «No material on or part of this website can be used without our express prior written permission» |
| [Olias](https://www.oliashomes.com/en/terms-of-use) | «You may not copy, reproduce, modify, distribute, display, or use any content» без согласия |
| [Foytina](https://www.foytina.com/terms) | любое использование — «only upon prior written permission» |
| [Island Blue](https://www.islandbluecyprus.com/content/terms-and-conditions), [Cybarco](https://www.cybarco.com/terms-of-use/), [SquareOne](https://squareone.com.cy/terms-and-conditions), [Zavos](https://www.zavos.com/terms-use) | застройщики, материалы только для личного некоммерческого использования |

### Закрыты

| Кандидат | Причина |
|---|---|
| [REMU, Bank of Cyprus](https://www.remuproperties.com), [Spitogatos](https://www.spitogatos.com.cy) | вместо страницы — проверка программы |
| [Danos](https://www.danosgroup.com), [Prime Property](https://www.prime-property.com), [SmartMove](https://www.smartmoveonline.com), [Cyprus Resales](https://www.cyprusresales.com), [JamesEdition](https://www.jamesedition.com), [Zoopla](https://www.zoopla.co.uk) | 403 и проверка на бота |
| [Century 21](https://century21.com.cy), [Aelios](https://aeliosproperties.com), [Properstar](https://www.properstar.com), [LuxuryEstate](https://www.luxuryestate.com) | отказ: 403, у LuxuryEstate 405 |
| [Электронные торги банков](https://www.eauction-cy.com) | robots.txt: `Disallow: /` |
| [HomeCyprus](https://www.homecyprus.com/terms-conditions-11) | запрещены «automated scripts or software» |
| [Kyero](https://www.kyero.com/en/docs/terms) | запрещены «any type of robot, spider, scraper» без согласия |
| [Altia](https://www.altia.com.cy/terms-conditions) | «solely for your own personal use», программы запрещены |
| [Your Overseas Home](https://www.youroverseashome.com/policies/terms-of-use/) | «MUST NOT: Republish material from this website in any form» |
| [Savills](https://www.savills.com/footer/terms-and-conditions.aspx) | «You may not make a permanent copy of or reproduce this website or any of its contents» |

### Проверили не до конца

- Международные порталы Rightmove, A Place in the Sun, Green-Acres, Tranio, HomesOverseas и Engel & Völkers: открываются,
  но страницу условий по прямой ссылке прочитать не удалось. Prian разрешает цитировать материалы с активной ссылкой, а
  об автоматическом сборе не пишет. Объём по нашим округам не считали.
- Банки: у CDB на странице изъятого жилья программа получает одно меню, каталог Hellenic Bank не нашли, AstroBank не
  открылся.
- CyprusBuyProperties, Meshiti, Cypriano, Cyprus Emerald, Cyfield, Aphrodite Hills и Cyprus Homes открываются, но объём и
  пересечение не считали.

## Официальные данные

| Ряд | Что даёт | Ограничение |
|---|---|---|
| [Договоры купли-продажи, DLS](https://portal.dls.moi.gov.cy/en/?p=81332) **[страница]** | число договоров по месяцам и округам | количество, а не цены |
| [Индекс цен жилья, Центральный банк](https://www.centralbank.cy/en/publications/residential-property-price-indices) **[страница]** | дома и квартиры по округам, 2010 Q1 = 100; последний выпуск — 2026 Q2 | построен на банковских оценках, выходит с задержкой |
| Разрешения на строительство, CYSTAT **[поиск]** | где собираются строить | разрешение не равно стройке |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) через [Geofabrik](https://download.geofabrik.de/europe/cyprus.html) | море, школы, магазины, медицина, дороги | отсутствие на карте не значит, что объекта нет |

Числа из этих рядов, даты и лицензии — в `docs/methodology.md`.

## Чего эти данные не показывают

- Цены сделок. Мы видим только цены предложения.
- Весь рынок. Bazaraki закрыт для программ, и часть объектов может быть только там.
- Тренд за годы. Собственная история начинается 15 ноября 2026 года, а полный охват — 22 декабря.
- Рынок вне 200–450 тыс. €. Соседние цены собираем раз в неделю и только для сравнения.
