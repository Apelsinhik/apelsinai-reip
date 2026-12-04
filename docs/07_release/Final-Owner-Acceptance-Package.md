# PHASE 11H — итоговый комплект владельца

Дата __________   Product Owner __________   SHA стенда __________

## Маршрут

1. Выполните штатный STATUS и откройте [основной Native](http://127.0.0.1:5174/). Для утверждения кандидата используйте выделенную установку и запишите её фактический SHA. Ожидаются готовые UI и API, схема 0012 и тема Native.
2. Проверьте две темы, десктоп и узкое окно. Откройте [реестр](http://127.0.0.1:5174/research/listings?version=0c48b25a-a837-4d13-bc22-4e567d85469c&row=1), [AI и доказательства](http://127.0.0.1:5174/research/ai?version=0c48b25a-a837-4d13-bc22-4e567d85469c&row=1), [GIS](http://127.0.0.1:5174/research/gis?version=0c48b25a-a837-4d13-bc22-4e567d85469c&basemap=spb-v4-7daabdb94aec), [отчёт](http://127.0.0.1:5174/research/reports?document=0bc7fb95-36c9-48a9-ab20-156dc04b43a6) и [паспорт Executive](http://127.0.0.1:5174/research/passports?document=1076a1ff-4a5a-4729-83d1-8b786a5fee5f&profile=executive). Ожидаются локальные шрифты, атрибуция карты, версии документов и одинаковый Content SHA-256 при смене профиля представления. [Маршрут BM-01](Phase-11-Owner-Brand-Acceptance-Package.md)
3. Пройдите только [UAT-01–16](Phase-11-Manual-UAT-Protocol.md). Импорт, новые результаты, печать и перезапуск выполняйте в отдельно согласованной копии. У контрольного CSV ожидаются 1 200 обработанных, 1 190 принятых, 5 в карантине и 5 исключённых. В математическом сценарии индекс изменяется с 1,00 до 1,20. На кандидате повторите произвольный полигон с клавиатуры по координатам.
4. Просмотрите [оставшиеся пункты доступности](../06_testing/Phase-11-Accessibility-Closure-Report.md), [состав Demo](Final-Demo-Release-Scope.md) и [матрицу прав](Final-Release-Asset-Manifest.md). Для замечаний запишите затронутый сценарий, эффект и принятое решение.
5. Сверьте [Release Readiness](Phase-11-Release-Readiness-Matrix.md). Решение о первом выпуске рассматривается после закрытия блокеров безопасности.

| Решение | Отметка владельца | Замечание, область допуска или доказательство |
| --- | --- | --- |
| Brand Acceptance | __________ | __________ |
| Functional UAT | __________ | __________ |
| Accessibility Remarks | __________ | __________ |
| Demo Release Scope | __________ | __________ |
| Release Asset Permissions | __________ | __________ |
| Final Release Decision | __________ | __________ |

Для UAT и Brand используются Accepted, Accepted with Remarks, Rejected и Not Tested. Доступность, состав, права и решение о выпуске фиксируются отдельно.

## PHASE 11H.1 · точки входа кандидата

Откройте основной Native по [локальному адресу](http://127.0.0.1:5174/) и сверяйте рабочий SHA по [манифесту](Final-Release-Candidate-Manifest.md). Для UAT-07 свободный полигон доступен с клавиатуры. Контрольную форму заполняйте и отправляйте в отдельно выделенной копии. Для просмотра откройте [печать паспорта Executive](http://127.0.0.1:5174/research/passports?print=1076a1ff-4a5a-4729-83d1-8b786a5fee5f&presentation=native&profile=executive) и [печать мониторинга](http://127.0.0.1:5174/research/reports?print=0bc7fb95-36c9-48a9-ab20-156dc04b43a6&presentation=native). Контрольная свежая печать — 4 и 11 страниц A4. Локальные копии предоставляются в закрытом контуре.

[UAT-01–16](Phase-11-Manual-UAT-Protocol.md) · [Приёмка BM-01](Phase-11-Owner-Brand-Acceptance-Package.md) · [Пункты доступности](../06_testing/Phase-11-Accessibility-Closure-Report.md) · [Состав](Final-Demo-Release-Scope.md) · [Права](Final-Release-Asset-Manifest.md)
