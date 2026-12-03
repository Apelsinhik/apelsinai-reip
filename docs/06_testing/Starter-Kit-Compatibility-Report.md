# Starter Kit Technical Compatibility

Изолированный эксперимент выполнен до внедрения на Node 24.17.0, React/React DOM 19.3.1, TypeScript 7.0.2 и Vite 8.4.0. Проверен закреплённый архив UI 0.4.0-rc.1 из Starter Kit 1.0.0-rc.1. Проба проверяла ESM, .d.ts, штатные CSS imports, ApplicationShell, ApplicationFooter, ProductIdentity, BrandSignature, метаданные и Browser URL для локальных assets.

TypeScript и production build прошли с текущими версиями проекта. Edge отрисовал результат, получил оригинальный знак и favicon, загрузил обе локальные части Manrope. Внешние запросы отсутствовали. Выборочная проверка итогового JS исключила неиспользованные фрагменты Developer Badge и Gantt. Vite сохраняет предупреждения о директивах use client в клиентском ESM и о существующем размере блока GIS. Firefox в текущем Playwright-окружении отсутствует. Safari/WebKit в проверку этой связки не входили.

Полный ApplicationShell пакета поддерживает плоский список ссылок. Для групп REIP, сохранения scoped query, закрытия меню по Escape и предсказуемого возврата фокуса использован адаптер в существующем React-приложении. В Native-профиль внедрены исходные компоненты идентичности, Footer и Breadcrumbs. По результатам этапа зафиксирован Level 2. [Архитектура](../03_architecture/Application-Foundation-Report.md)
