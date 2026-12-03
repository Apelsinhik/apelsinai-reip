# Публичный и локальный Native-профили

## Публичная сборка

Профиль по умолчанию загружается из существующего REIP и его lockfile. UI использует системный шрифт и нейтральный вид. Vite выбирает публичный вход при production build и не копирует внешний каталог public. Карты и модельные файлы не входят в дистрибутив. Для публичного dev-сервера закрыты пути private и локального комплекта. Файлы private и архивы исключены из Git. Sourcemaps выключены.

```powershell
npm.cmd --prefix frontend ci --ignore-scripts --no-audit --no-fund
npm.cmd --prefix frontend run build
```

## Локальный Native

С владельческим допуском запустить подготовку из корня REIP. Указать каталог утверждённой поставки. Подготовка проверяет зафиксированный SHA-256 архива, версию и схему конфигурации, пишет только игнорируемый payload. Скрипты и шаблоны из мастер-комплекта не исполняются. Пакет и проприетарные файлы не попадают в публичный lockfile.

```powershell
.\.venv\Scripts\python.exe scripts/prepare_native_brand.py <путь-к-утверждённому-комплекту>
npm.cmd --prefix frontend run build:native
```

Native выдаётся в frontend/private/native-brand/dist. Для локального управляемого dev-процесса используется запись REIP_LOCAL_FRONTEND_MODE=native в frontend/.env.development.local. На публичную команду build эта настройка не влияет. Для отдельного просмотра production Native используется Vite preview --mode native с нужным локальным API proxy. Исходные проектные БД и API остаются совместимыми. Для визуального отката вернуться к ранее проверенной ревизии frontend и удалить только собственную настройку Native из локальной конфигурации.

Закрытая сборка, PDF и скриншоты остаются в локальной среде. Автоматическая публикация bundles или скриншотов не настроена. [Матрица прав](../04_data_governance/Brand-Asset-Publication-Matrix.md)
