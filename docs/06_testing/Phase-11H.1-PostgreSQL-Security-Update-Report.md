# PHASE 11H.1 — обновление безопасности PostgreSQL

**Passed.** Выделенный GIS-кластер REIP переключён с PostgreSQL 16.3 на 16.16, Windows x64. PostGIS 3.7.0, рабочая схема 0012 и GIS 0005 сохранены. Общая установка и прежние бинарники сохранены для своих профилей.

| Компонент | Контроль |
| --- | --- |
| EDB PostgreSQL 16.16-3 x64 ZIP | 378 063 326 байт. Опубликованный SHA-256 aef2668e9caf7cb7106335b57b098cb400afe9796912a28f9404de0f5d075ac1 совпал. postgres, pg_ctl, psql, pg_dump и pg_restore — 16.16. |
| OSGeo PostGIS 3.7.0 x64 ZIP | 83 902 932 байта. Опубликованный MD5 7b80c940215e9e9d03a33ff36e1e121b и ранее сверенный SHA-256 d7e6f505f44e8ae1668a87b79104713fe39fe8ef3dbb4cee5ece9b32874a654a совпали. |
| Бинарные зависимости | PE x64. OpenSSL EDB 3.5.10, GEOS 3.15.1, PROJ 9.8.1, GDAL 3.13.1. Семь общих DLL сохранены из EDB. Реальные пространственные операции подтверждены. |

[Версии PostgreSQL](https://www.postgresql.org/support/versioning/) · [EDB ZIP](https://www.enterprisedb.com/download-postgresql-binaries) · [PostGIS Windows](https://postgis.net/documentation/getting_started/install_windows/released_versions/) · [Совместимость](Phase-11H.1-PostGIS-Compatibility-Report.md)

- Изучены 16.4–16.16. Обе базы используют B-tree и GiST, PostGIS и PL/pgSQL. Партиционированных таблиц, логических слотов, pgcrypto, btree_gist и ltree нет. Схема reip переиндексирована на копии обеих баз, подтверждены 88 индексов рабочей и 81 тестовой БД. Табличные хэши сошлись.
- Согласованный снимок восстановлен на 16.16 за 31,29 с. Тот же снимок восстановлен на прежней 16.3 за 24,50 с в отдельной репетиции возврата. Проверены 21 версия, 13 039 наблюдений и SHA. Потерь относительно снимка и новых прикладных миграций нет.
- Перед переключением проверены 51 файл предоперационного снимка и 2 089 файлов холодной копии. Кандидат прошёл рабочую проверку с запрещённой записью. После подтверждения readiness запись штатно разрешена.
- Подтверждены loopback, SCRAM и раздельные ограниченные роли. Тестовая роль получила отказ на рабочей БД. Прежний профиль 08.3 сохранил схему 0010, его API подтвердил готовность.
- Сохранены прежние бинарники и кластер. Размещение экземпляра резервной копии на другом физическом носителе ожидает допуска каталога.

[Бюллетени PostgreSQL 16](https://www.postgresql.org/support/security/16/) · [Примечания 16.15](https://www.postgresql.org/docs/16/release-16-15.html) · [Примечания 16.16](https://www.postgresql.org/docs/16/release-16-16.html) · [Переключение и возврат](../07_release/Phase-11H.1-Upgrade-and-Rollback-Procedure.md)
