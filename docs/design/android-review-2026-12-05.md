# Проверка интерфейса Android к 5 декабря

Вклад Uberbell в [#51](https://github.com/p0ll0l/ArduinoProject/issues/51). Результаты проверены на Android API 37 в эмуляторе. Стартовая сборка и тестовый APK получены из ветки Android. Для показаний использовались пакеты, записанные тестом в локальную базу.

| Что проверено | Результат | Подтверждение |
| --- | --- | --- |
| Недоступные данные и отсчёты АЦП | При `NO_RTC` обзор подписывает время приёма. Для `NA` скринридеру доступны подписи об отсутствии температуры и влажности. Экран устройства показывает граничные значения 0 и 1023 в отсчётах АЦП. | `DashboardFlowTest.labelsUnavailableReadingsAndAnalogUnits`, [#57](https://github.com/p0ll0l/ArduinoProject/issues/57) и [11fe766](https://github.com/p0ll0l/ArduinoProject/commit/11fe766) |
| Прежние записи после обновления | Чтение существующей SQLite сохраняет показания. Старые строки с `NO_RTC` остаются в «Без комнаты» с признаком неизвестного времени замера. | `StationTest.upgradeShowsOldArduinoRecordsAndHidesFormerDemoHistory` |
| История и комнаты | Пустая история показывается с нулевым счётчиком. Смена периода, комнаты и локального профиля проходит в одном сценарии. | `DashboardFlowTest.createRoomBrowseEmptyHistoryAndSwitchProfiles` |
| Масштаб шрифта 130% | Тест недоступных значений и подписей датчиков пройден при увеличенном системном шрифте. | Повторный запуск `labelsUnavailableReadingsAndAnalogUnits` |
| Управление реле | Пять [эскизов Android](android-wireframes.md) показывают ожидание ответа платы и подтверждённое состояние выхода. Сквозная проверка физического управления относится к #112 и #114. | [#112](https://github.com/p0ll0l/ArduinoProject/issues/112), [#114](https://github.com/p0ll0l/ArduinoProject/issues/114) |

Сборка `assembleDebug` успешна. Пройдено 8 модульных и 15 инструментальных тестов. При общем ревью нужно сверить итоговые макеты из #50, пройти те же сценарии на целевом телефоне и проверить чтение подписей с TalkBack.

[Общие результаты дизайн-ревью команды](https://github.com/p0ll0l/ArduinoProject/blob/5cd32fdcae5f647a35e368c303cce3609c1ef8dc/docs/interface-review-2026-12-05.md)
