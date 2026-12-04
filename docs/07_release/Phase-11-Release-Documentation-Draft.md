# APELSINAI / REIP v1.0 Demo — проект комплекта выпуска

## Release Scope и Release Notes Draft

Цель — локальная демонстрация архитектуры и исследовательских сценариев на авторских синтетических данных. Проверенный код e64b5a3 включает импорт и качество данных, реестр трёх типов объектов, аналитику, локальные AI и E5, GIS и кадастровые кандидаты, тепловые карты, пространственные признаки, Feature Studio, ML Lab, математический конструктор, мониторинг, семь видов отчётов и паспорта. Public использует нейтральное представление, локальный Native соответствует BM-01 Level 2 в проверенном объёме. PHASE 11 добавляет результаты инженерной приёмки и настоящий проект документации. Статус выпуска — RELEASE BLOCKED.

## Known Limitations

Демонстрационные данные синтетические. AI экспериментальный, Qwen зависит от RAM, а проверки независимого реального корпуса запланированы отдельно. Метрики ML описывают синтетические эксперименты. GIS ограничен проекцией 10 000 строк, локальным пакетом центрального Санкт-Петербурга и покрытием допущенных слоёв. Реальные автоматические интеграции Авито, ЦИАН и НСПД отложены. Контур локальный, защищённая многопользовательская эксплуатация требует отдельной архитектуры. Открыты отдельные критерии доступности, включая скринридер, GIS и полноценную PDF/UA-проверку. [Матрица выпуска](Phase-11-Release-Readiness-Matrix.md)

## Installation Guide и Quick Start Guide

На отдельной установке подготовьте Python, Node и PostgreSQL, создайте .venv из закреплённых зависимостей, выполните npm ci и production build. Первичная установка требует доступа к источникам пакетов либо подготовленному локальному кэшу. Приложение после настройки работает локально. Выполните START_APELSINAI.bat, откройте [REIP](http://127.0.0.1:5174/) и проверьте STATUS_APELSINAI.bat. Импортируйте авторский `tests/fixtures/synthetic/apelsinai_demo.csv` с пометкой synthetic в испытательной копии. Для штатной остановки принадлежащего копии стенда используйте STOP_APELSINAI.bat. [Установка](Local-Startup-Guide.md) · [Однокнопочный запуск](One-Click-Startup-Guide.md)

## User Guide и Administrator Guide

Практический маршрут владельца содержит [UAT-01–16](Phase-11-Manual-UAT-Protocol.md). По отдельным модулям доступны [AI](AI-User-Guide.md), [E5](Semantic-Search-User-Guide.md), [GIS](GIS-Analysis-User-Guide.md), [ML](ML-User-Guide.md), [математические сценарии](Mathematical-Model-Builder-User-Guide.md), [мониторинг](Market-Monitoring-User-Guide.md) и [паспорт](Analytical-Property-Passport-User-Guide.md). Администратор сверяет рабочий профиль, миграцию 0012, /healthz, /readyz и слушатели loopback. Отдельный профиль и кластер обязательны для восстановления и экспериментов с изменениями.

## Backup & Recovery Guide и Security & Data Governance Guide

Запускайте согласованное резервирование и проверяйте снимок до пробного восстановления в отдельном кластере. Для полного Native дополнительно учитывайте внешние модели, картографию, установочные бинарники и закрытые ресурсы. Ограничения прав действуют раздельно для локальной обработки, AI, передачи и публикации. Сведения об инциденте и решения по допускам ведутся отдельно от содержимого секретов. [Восстановление](Backup-Recovery-Guide.md) · [Управление правами](../04_data_governance/Security-and-Data-Governance.md) · [PHASE 11](../04_data_governance/Phase-11-Data-Governance-Assessment.md)

## Dependency & License Register, System Requirements и Troubleshooting Guide

Проверенная среда — Windows, Python 3.12.7, Node 24.17.0, PostgreSQL 16.3 и PostGIS 3.7.0, Intel Core i3-10105, 16 ГБ RAM, NVIDIA GT 1030. Это конфигурация измерений. Для Qwen при старте требуется около 6 254 МиБ доступной памяти с учётом резерва. При недоступной модели доступны правила и сохранённые результаты. При E5 resource limit повторяйте единственный запрос после завершения тяжёлых операций. При сбое проверьте штатный STATUS, readiness, профиль, свободное место и локальный журнал. [Лицензии](../04_data_governance/Phase-11-Dependency-License-Register.md) · [Измерения](../06_testing/Phase-11-Performance-Baseline.md)

## Data Source Manifest, AI Model Manifest и GIS Source Manifest

Контрольный корпус авторский и синтетический. Реестр версий и шаблоны лицензирования источников приведены в [Data Dictionary](../04_data_governance/Data-Dictionary.md) и [системном отчёте](../06_testing/Phase-11-System-Testing-Report.md). Модели и ревизии закреплены в [AI Model Manifest](../05_ai_ml/Model-Manifest.md). Подложка spb-v4-7daabdb94aec, версия Protomaps v4 от 2 декабря 2026, SHA-256 f9c82044016c6fc789c485327960df40d8cc997e07960cf18e0f6c05da4ea67f. Подробности ресурсов и атрибуции — [Cartographic Source Manifest](Cartographic-Source-Manifest.md).

## Native Build Manifest и Public Build Manifest

Native — Kit 1.0.0-rc.1, UI 0.4.0-rc.1, токены 0.3.0, локальный Manrope и шаблон reip-native-3. Полный манифест и фирменные артефакты хранятся локально. Public — package-lock.json, отдельный Vite production build, публичные зависимости, нейтральный интерфейс, 19 файлов dist в проверке. [Архитектура сборок](../03_architecture/Public-Private-Build-Architecture.md) · [Проверка сборок](../06_testing/Phase-11-Clean-Installation-Report.md)

## Acceptance Matrix и Release Readiness Report

[RTM](../02_requirements/RTM.md) · [Системный отчёт](../06_testing/Phase-11-System-Testing-Report.md) · [Brand Acceptance](Phase-11-Owner-Brand-Acceptance-Package.md) · [Ручная UAT](Phase-11-Manual-UAT-Protocol.md) · [Решение о готовности](Phase-11-Release-Readiness-Matrix.md)

## Итоговый проект PHASE 11H

Состав Demo и ограничения, в том числе действующие границы AI, GIS, исторических данных и прав, собраны в [Final Demo Release Scope](Final-Demo-Release-Scope.md). Состав публичного и локального комплектов указан в [манифесте прав](Final-Release-Asset-Manifest.md). Кандидат поддерживает ввод произвольного полигона с клавиатуры. Решение по его переключению принимается после регрессии и устранения блокеров.

Перед Demo требуется завершить RISK-23 и обновление PostgreSQL с проверкой PostGIS. Второй физический носитель требует допуска. Для ассистивных сценариев и PDF/UA сохраняются открытые критерии. [Инженерное заключение](../06_testing/Phase-11H-Blocker-Closure-Report.md)
