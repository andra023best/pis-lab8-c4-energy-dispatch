workspace "ІС диспетчеризації гібридного енергозабезпечення" "Модель C4 системи диспетчеризації енергозабезпечення багатоквартирного будинку (ЛР № 8)" {

    !impliedRelationships false
    !docs docs
    !adrs docs/adrs

    model {
        // Особи — основні актори ЛР № 6; голову й бухгалтера ОСББ об'єднано в «Правління ОСББ»,
        // як зовнішню сутність DFD ЛР № 3 «Правління і бухгалтерія ОСББ»
        dispatcher = person "Енергодиспетчер" "Стежить за живленням, налаштовує пороги відсікання" "Особа"
        technician = person "Черговий технік" "Оглядає ДГУ й підтверджує пуск" "Особа"
        board = person "Правління ОСББ" "Голова й бухгалтер: ціна пального, звіти витрат" "Особа"
        resident = person "Мешканець будинку" "Дивиться статус живлення" "Особа"

        // Зовнішні системи — другорядні актори ЛР № 6
        osr = softwareSystem "Сервіс графіків ОСР" "Публікує графік відключень" "Зовнішня система"
        equipment = softwareSystem "Силове обладнання" "Інвертори, АКБ, контактори будинку" "Зовнішня система"
        dguController = softwareSystem "Контролер ДГУ" "Пускає й зупиняє генератор" "Зовнішня система"
        notification = softwareSystem "Служба сповіщень" "Telegram і Push-повідомлення" "Зовнішня система"
        accounting = softwareSystem "Облікова система ОСББ" "Бухгалтерський облік (1С/BAS)" "Зовнішня система"

        ed = softwareSystem "ІС диспетчеризації енергозабезпечення" "Керує живленням будинку під час відключень" "Розроблювана система" {
            web = container "Веб-застосунок" "Кабінети працівників і сторінка статусу" "React, TypeScript" "Контейнер,Веб-застосунок"
            api = container "Сервер застосунку" "Вхід, пороги, наряди, звіти" "ASP.NET Core 8" "Контейнер"
            automation = container "Сервіс автоматики" "Цикл реального часу в електрощитовій" ".NET 8 Worker Service" "Контейнер" {
                group "Вхідні адаптери" {
                    commandEndpoint = component "Приймач команд" "Отримує підтвердження й нові пороги" "gRPC" "Компонент"
                    scheduler = component "Планувальник" "Запускає цикли за таймером" "BackgroundService" "Компонент"
                }
                group "Ядро застосунку" {
                    dguControl = component "Керування ДГУ" "Наряд, пуск і перемикання ДГУ" "C#" "Компонент"
                    loadShedding = component "Керування відсіканням" "Відключає групи за порогами" "C#" "Компонент"
                    forecast = component "Прогноз автономності" "Рахує, на скільки вистачить АКБ" "C#" "Компонент"
                }
                group "Вихідні адаптери" {
                    notificationAdapter = component "Адаптер сповіщень" "Надсилає наряди й тривоги" "HttpClient" "Компонент"
                    dguAdapter = component "Адаптер контролера ДГУ" "Регістри контролера ДГУ" "NModbus" "Компонент"
                    repositories = component "Репозиторії" "Читання й запис бази даних SQL Server" "Dapper" "Компонент"
                    equipmentAdapter = component "Адаптер обладнання" "Регістри інверторів і контакторів" "NModbus" "Компонент"
                    osrClient = component "Клієнт графіків ОСР" "Завантажує графік відключень" "HttpClient" "Компонент"
                }
            }
            db = container "База даних" "Телеметрія, налаштування, наряди, облік" "SQL Server 2022" "Контейнер,База даних"
        }

        // ---------------- Рівень 1 — системний контекст (без технологій)
        dispatcher -> ed "Налаштовує пороги, стежить за живленням"
        technician -> ed "Підтверджує пуск ДГУ"
        board -> ed "Вносить ціну пального, отримує звіти"
        resident -> ed "Дивиться статус живлення"
        ed -> osr "Завантажує графік відключень"
        ed -> equipment "Відключає групи навантаження"
        ed -> dguController "Керує пуском ДГУ"
        ed -> notification "Надсилає наряди й тривоги" "" "Асинхронна взаємодія"
        ed -> accounting "Передає акти витрат"
        notification -> technician "Доставляє наряд"
        notification -> dispatcher "Доставляє тривоги"

        // ---------------- Рівень 2 — контейнери
        dispatcher -> web "Налаштовує пороги" "HTTPS"
        technician -> web "Підтверджує пуск ДГУ" "HTTPS"
        board -> web "Отримує звіти" "HTTPS"
        resident -> web "Дивиться статус" "HTTPS"
        web -> api "Викликає API" "JSON/HTTPS"
        api -> db "Читає й записує дані" "SQL"
        api -> automation "Передає підтвердження й пороги" "gRPC"
        api -> accounting "Передає акти витрат" "CSV/HTTPS"
        automation -> db "Зберігає телеметрію й події" "SQL"
        automation -> equipment "Опитує й керує" "Modbus"
        automation -> dguController "Пускає й перемикає ДГУ" "Modbus TCP"
        automation -> osr "Завантажує графік" "JSON/HTTPS"
        automation -> notification "Надсилає наряди й тривоги" "JSON/HTTPS" "Асинхронна взаємодія"

        // ---------------- Рівень 3 — компоненти Сервісу автоматики
        api -> commandEndpoint "Передає підтвердження й пороги" "gRPC"
        commandEndpoint -> dguControl "Передає підтвердження пуску"
        commandEndpoint -> loadShedding "Передає нові пороги"
        scheduler -> loadShedding "Запускає цикл щосекунди"
        scheduler -> forecast "Запускає прогноз щогодини"
        loadShedding -> dguControl "Ініціює пуск ДГУ при SoC ≤ 15 %"
        loadShedding -> equipmentAdapter "Відключає групи"
        loadShedding -> repositories "Зберігає команди"
        dguControl -> dguAdapter "Пускає й перемикає ДГУ"
        dguControl -> repositories "Зберігає наряд і сесію"
        dguControl -> notificationAdapter "Передає наряд і тривоги" "" "Асинхронна взаємодія"
        forecast -> osrClient "Отримує графік"
        forecast -> repositories "Зберігає прогноз"
        forecast -> equipmentAdapter "Вмикає прискорений заряд"
        repositories -> db "Читає й записує" "SQL"
        equipmentAdapter -> equipment "Читає й пише регістри" "Modbus"
        dguAdapter -> dguController "Читає й пише регістри" "Modbus TCP"
        osrClient -> osr "Запитує графік" "JSON/HTTPS"
        notificationAdapter -> notification "Надсилає повідомлення" "JSON/HTTPS" "Асинхронна взаємодія"

        // ---------------- Розгортання
        prod = deploymentEnvironment "Production" {
            deploymentNode "Пристрій користувача" "" "Браузер на ПК чи смартфоні" {
                webInstance = containerInstance web
            }
            deploymentNode "Хмара Cloudflare" "" "Хмарні сервіси" {
                tunnel = infrastructureNode "Тунель доступу" "Захищений вхід без відкритих портів" "Cloudflare Tunnel" "Інфраструктурний вузол"
                backupStorage = infrastructureNode "Сховище копій" "Зашифровані копії бази даних" "Cloudflare R2" "Інфраструктурний вузол"
            }
            deploymentNode "Електрощитова будинку" "" "Шафа автоматики з ДБЖ" {
                deploymentNode "Промисловий ПК" "" "Ubuntu 24.04, Docker" {
                    proxy = infrastructureNode "Зворотний проксі" "Роздає сайт, передає запити API" "nginx" "Інфраструктурний вузол"
                    apiInstance = containerInstance api
                    automationInstance = containerInstance automation
                    dbInstance = containerInstance db
                }
            }
        }
        webInstance -> tunnel "Відкриває сайт" "HTTPS 443"
        tunnel -> proxy "Передає запити" "HTTPS-тунель"
        proxy -> apiInstance "Передає запити API" "HTTP 8080"
        dbInstance -> backupStorage "Щодня копіює базу" "HTTPS"
    }

    views {
        properties {
            "structurizr.metadata" "false"
        }

        systemContext ed "Context" "Хто користується системою і з якими системами вона взаємодіє" {
            title "Діаграма системного контексту: ІС диспетчеризації енергозабезпечення"
            include *
        }

        container ed "Containers" "З яких застосунків і сховищ складається система" {
            title "Діаграма контейнерів: ІС диспетчеризації енергозабезпечення"
            include *
        }

        component automation "Components" "Компоненти Сервісу автоматики у стилі «порти й адаптери»" {
            title "Діаграма компонентів: контейнер «Сервіс автоматики»"
            include *
            // базу даних не показано: усі звернення до неї проходять через «Репозиторії» (рис. контейнерів)
            exclude db
        }

        dynamic ed "UC06" "Як система забезпечує живлення від ДГУ при критичному розряді АКБ" {
            title "Динамічна діаграма: UC-06 «Забезпечити живлення від ДГУ»"
            automation -> equipment "Фіксує SoC ≤ 15 %"
            automation -> db "Читає рівень пального"
            automation -> dguController "Перевіряє стан двигуна"
            automation -> db "Створює наряд на пуск"
            automation -> notification "Надсилає наряд"
            notification -> technician "Доставляє наряд"
            technician -> web "Підтверджує готовність ДГУ"
            web -> api "Передає підтвердження"
            api -> automation "Передає підтвердження"
            automation -> dguController "Пускає ДГУ, перемикає навантаження"
            automation -> db "Відкриває сесію генерації"
        }

        deployment ed prod "Deployment" "Де працюють контейнери в робочому середовищі" {
            title "Діаграма розгортання: середовище Production"
            include *
            exclude relationship==webInstance->apiInstance
        }

        styles {
            element "Element" {
                color #000000
                stroke #000000
                fontSize 40
                width 580
                height 400
            }
            element "Особа" {
                shape Person
                background #ffffff
                width 580
                height 480
            }
            element "Розроблювана система" {
                background #cfe2f3
                stroke #1f5f99
                width 900
                height 440
            }
            element "Зовнішня система" {
                background #ffffff
                stroke #555555
                border dashed
            }
            element "Контейнер" {
                background #cfe2f3
                stroke #1f5f99
                width 660
            }
            element "Веб-застосунок" {
                shape WebBrowser
            }
            element "База даних" {
                shape Cylinder
            }
            element "Компонент" {
                background #e8f1fa
                stroke #1f5f99
            }
            element "Інфраструктурний вузол" {
                background #f2f2f2
                stroke #555555
                width 660
            }
            element "Deployment Node" {
                background #ffffff
                stroke #555555
                fontSize 40
            }
            element "Boundary" {
                fontSize 40
                stroke #1f5f99
            }
            element "Group" {
                color #1f5f99
                stroke #1f5f99
                fontSize 40
            }
            element "Diagram:Title" {
                fontSize 52
            }
            element "Diagram:Description" {
                fontSize 36
            }
            relationship "Relationship" {
                color #333333
                style dashed
                fontSize 34
                width 240
            }
            relationship "Асинхронна взаємодія" {
                style dotted
            }
        }
    }
}
