# ArduinoProject — умный дом на Arduino Nano

Локальная система мониторинга дома: Arduino Nano, приёмник данных для ПК и приложение Android.

## Быстрые ссылки

- [GitHub Projects — Kanban и актуальная диаграмма Ганта](https://github.com/users/p0ll0l/projects/1)
- [Приложение Android: сборка, авторизация, комнаты, история и Bluetooth](android/SmartHouse/README.md)
- [Bluetooth-протокол телеметрии](receiver/PROTOCOL.md)
- [Протокол управления реле](receiver/RELAYS.md)
- [Приёмник для ПК](receiver/README.md)

## Собрать и загрузить прошивку

Установите PlatformIO Core или откройте корень репозитория в VS Code с расширением PlatformIO. Основное окружение `nano` настроено в [platformio.ini](platformio.ini) для Arduino Nano ATmega328P с новым загрузчиком.

```bash
pio run -e nano
pio run -e nano -t upload --upload-port PORT
pio device monitor --port PORT --baud 9600
```

Файл прошивки находится в `.pio/build/nano/firmware.hex`. В мониторе порта ожидается строка с ID замера и полями `T:`, `H:`, `L:`, `CO:` и `DT:`. Детали см. в [протоколе телеметрии](receiver/PROTOCOL.md).

## Лабораторные работы и проектные материалы

- [ЛР №5 — оценка объёма и трудоёмкости](docs/lr5-work-estimates.xlsx)
- [ЛР №8 — реестр рисков](docs/lr8-risk-register.docx)
- [ЛР №9 — исходный отчёт, срез на 09.12.2026](docs/lr9-evm-report.pdf)
- [ЛР №9 — актуализация по диаграмме Projects на 15.12.2026](docs/lr9-gantt-addendum-2026-12-15.md)
- [ЛР №10–14 — оперативное управление](docs/lr10-14-operations.pdf)
- [ЛР №15–16 — отчёт и состояние закрытия проекта](docs/lr15-16-project-closure.md)
- [ЛР №15–16 — официальный PowerPoint для защиты](docs/defense.pptx)
- [ЛР №15–16 — дополнительная HTML-презентация](docs/lr15-16-presentation.html)
- [Сценарий слайдов и источники](docs/lr15-16-presentation-outline.md)
- [Устав и ИСР проекта](docs/ИСР_Умный_дом.docx)
- [Техническая оценка CR-001](docs/cr-001-embedded-review.md)
- [Дизайн-ревью Android и ПК](docs/interface-review-2026-12-05.md)

## Статус и ограничения

Даты и зависимости плана ведутся в GitHub Projects; диаграмма Excel не является активным планом. На 15.12.2026 доска содержит 138 карточек: 87 готовы, 51 открыта. У всех карточек задан диапазон дат, все 51 открытые задачи заканчиваются 16 декабря включительно. Это сдвиг плана, а не подтверждение фактического завершения.

Реальные стендовые испытания, регрессия и UAT ещё не подтверждены. Поэтому задачи физической проверки и приёмки оставлены открытыми. В текущем `main/docs` отдельные материалы ЛР №1–4 и №6–7 не найдены.
