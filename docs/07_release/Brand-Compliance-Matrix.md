# Итоговая матрица Brand Compliance

Статусы относятся к границе указанной проверки. Открытые проверки имеют статус Not Tested или Blocked. Право согласовывать отклонения сохраняется за Product Owner.

| ID | Направление и источник | Фактическое состояние и доказательство | Статус | Критичность и действие |
|---|---|---|---|---|
| BC-01 | Native Brand, BM-01 | Зарегистрированный пакет, имя/подпись и метаданные, runtime и hash-bound gate | Passed | Высокая. Ручная визуальная оценка отдельно |
| BC-02 | Original Assets, манифест Kit | SHA SVG, favicon и шрифтов в Native dist совпадают с источниками | Passed | Высокая. Локальные права |
| BC-03 | Text Identity, Visual and Text Identity Matrix | Проверка 16 названий, локализация действий и приложений | Passed | Средняя. Сверка редких ошибок по сценариям остаётся в UAT |
| BC-04 | Tokens и Typography, Kit 0.3.0 | Ссылки проверены по каталогу, браузер сверяет производные роли в двух темах | Passed | Высокая. Оригинал Manrope |
| BC-05 | ProductConfig, схема Kit | Исходный валидатор принял фактическую конфигурацию маршрутов | Passed | Высокая. Проверка сборки |
| BC-06 | Application Foundation | Шапка, рейка, подвал и переключатели темы. Runtime, клавиатура и кадры | Passed | Высокая. Полная UAT отдельно |
| BC-07 | Common / Specialized Components | Оригинальные UI-контракты и перечисленные вендорные адаптеры. Регрессия форм, выборов, состояний и маршрутов | Passed | Средняя. См. Component Integration Matrix |
| BC-08 | Analytical Visualization | Проверка таблиц, тем, значений и сценариев в существующих компонентах | Passed | Высокая. Специализированные визуальные альтернативы в реестре |
| BC-09 | GIS Visualization | Локальный PMTiles, подписи, атрибуция, выбор через списки | Passed | Высокая. Эквивалентность сложных жестов открыта |
| BC-10 | Reporting и Passports | `reip-native-3`, фактический комплект PDF и собственный отчёт | Passed | Высокая. PDF/UA открыт |
| BC-11 | Responsive Layout | Маршруты на 320–1920 px, результаты измерения и кадры | Passed | Высокая. Переполнение отслеживается |
| BC-12 | Accessibility, WCAG 2.2 AA | Автоматизированная и инженерная проверка. Полный комплект пользовательских и AT сценариев открыт | Not Tested | Высокая. Accessibility Findings Register |
| BC-13 | Public Build | Сборка без закрытого комплекта, статическое правило в CI | Passed | Высокая. Ограниченный объём доказательства |
| BC-14 | Native Build | Local production, проверка SHA и среды браузером | Passed | Высокая. Местный допуск |
| BC-15 | Security и Data Governance | Проверки дерева Git и состава Public, сравнение данных | Passed | Высокая. Legacy-ротация отдельным решением |
| BC-16 | Functional Regression | Pytest, Playwright, расширенная проверка сохранённых синтетических сценариев | Passed | Высокая. Реальный рынок отдельно |
| BC-17 | Owner Acceptance и Level 3 | Ручная подпись владельца и права внешнего распространения открыты | Blocked | Высокая. Сохранить Level 2 и провести ручную приёмку |

[Сборки](../06_testing/Phase-10.9-Public-Native-Build-Verification.md) · [WCAG](../06_testing/WCAG-2.2-Accessibility-Assessment.md) · [Пакет владельца](Unified-Brand-Acceptance-Package.md)
