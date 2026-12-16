workspace "ІС диспетчеризації гібридного енергозабезпечення" "Модель C4 системи диспетчеризації енергозабезпечення багатоквартирного будинку (ЛР № 8)" {

    !impliedRelationships false
    !docs docs
    !adrs docs/adrs

    model {
        // Особи — основні актори ЛР № 6 (стейкхолдери ST-01…ST-05 ЛР № 1)
        dispatcher = person "Енергодиспетчер" "Контролює режими живлення, налаштовує пороги SoC, отримує тривоги (ST-01)"
        technician = person "Черговий технік" "Отримує наряд, оглядає ДГУ й підтверджує готовність до пуску (ST-02)"
        head = person "Голова ОСББ" "Встановлює ціну пального, отримує звіт про собівартість енергії (ST-03)"
        accountant = person "Бухгалтер ОСББ" "Отримує звіти й акти витрат (ST-05)"
        resident = person "Мешканець будинку" "Переглядає статус живлення й прогноз автономності без входу в систему (ST-04)"

        // Зовнішні системи — другорядні актори ЛР № 6 (ES-01…ES-04, DEP-03 ЛР № 1)
        osr = softwareSystem "Сервіс графіків ОСР" "Надає графік погодинних відключень за чергою будинку (ES-01)" "External"
        equipment = softwareSystem "Силове обладнання будинку" "Інвертори, BMS АКБ, контактори ГРЩ, станція керування ліфтами, датчик пального (ES-02)" "External"
        dguController = softwareSystem "Контролер ДГУ SmartGen" "Виконує пуск, перемикання й зупинку ДГУ, передає параметри двигуна (ES-03)" "External"
        notification = softwareSystem "Служба сповіщень" "Доставляє наряди, нагадування й тривоги на мобільні пристрої: Telegram Bot API, Push (DEP-03)" "External"
        accounting = softwareSystem "Облікова система ОСББ" "Приймає акти витрат пального й енергії, 1С/BAS (ES-04)" "External"

        ed = softwareSystem "ІС диспетчеризації енергозабезпечення" "Прогнозує автономність, відсікає навантаження за порогами SoC, керує ДГУ, рахує собівартість енергії" {
            web = container "Веб-застосунок" "Кабінети диспетчера й правління, екран наряду техніка, публічна сторінка статусу для мешканців" "TypeScript, React (SPA, PWA)" "Browser"
            api = container "Сервер застосунку" "Автентифікація з 2FA, пороги SoC, наряди, тривоги, звіти собівартості, статус живлення" "C#, ASP.NET Core 8 Web API"
            automation = container "Сервіс автоматики" "Цикл реального часу: телеметрія, відсікання навантаження, керування ДГУ, прогноз автономності; працює без інтернету" "C#, .NET 8 Worker Service" {
                group "Вхідні адаптери" {
                    commandEndpoint = component "Приймач команд" "Приймає підтвердження наряду й повідомлення про зміну порогів" "gRPC-сервіс (Grpc.AspNetCore)"
                    scheduler = component "Планувальник циклів" "Запускає цикл телеметрії щосекунди (FR-04) і синхронізацію графіка щогодини (FR-01)" ".NET BackgroundService"
                }
                group "Ядро застосунку" {
                    loadShedding = component "Керування відсіканням" "Відсікає групи за порогами SoC; при SoC ≤ 15 % ініціює UC-06 (UC-05, спостерігач порогів)" "C#-модуль"
                    dguControl = component "Керування ДГУ" "Перевіряє готовність ДГУ, формує наряд, пускає й перемикає навантаження (UC-06, UC-07)" "C#-модуль"
                    forecast = component "Сервіс прогнозу автономності" "Розраховує дефіцит і автономність, задає прискорений заряд АКБ (UC-02, UC-03)" "C#-модуль"
                }
                group "Вихідні адаптери" {
                    repositories = component "Репозиторії SQL Server" "Реалізують ІРепозиторій… обладнання, працівників, нарядів і порогів (патерн Repository)" "C#, Dapper"
                    equipmentAdapter = component "Адаптер силового обладнання" "Читає регістри інверторів і BMS, керує контакторами (патерн Adapter)" "C#, NModbus"
                    dguAdapter = component "Адаптер контролера ДГУ" "Реалізує ІКонтролерДГУ поверх регістрів SmartGen (патерн Adapter)" "C#, NModbus"
                    osrClient = component "Клієнт графіків ОСР" "Отримує графік відключень черги будинку (патерн Adapter)" "C#, HttpClient"
                    notificationAdapter = component "Адаптер сповіщень" "Реалізує ІСповіщення: формує текст і надсилає з повторними спробами (патерн Adapter)" "C#, HttpClient"
                }
            }
            db = container "База даних EnergyDispatch" "21 таблиця ЛР № 4: телеметрія, графік і прогноз, налаштування, журнал подій, облік (D1–D5)" "Microsoft SQL Server 2022" "Database"
        }

        // ---------------- Рівень 1 — системний контекст (без технологій)
        dispatcher -> ed "Контролює режими живлення, налаштовує пороги SoC, переглядає тривоги"
        technician -> ed "Підтверджує готовність ДГУ за нарядом"
        head -> ed "Встановлює ціну пального, отримує звіт про собівартість"
        accountant -> ed "Отримує звіти й акти витрат"
        resident -> ed "Переглядає статус живлення й прогноз автономності"
        ed -> osr "Отримує графік погодинних відключень"
        ed -> equipment "Збирає телеметрію, відсікає групи навантаження"
        ed -> dguController "Пускає, перемикає й зупиняє ДГУ"
        ed -> notification "Надсилає наряди, нагадування й тривоги"
        ed -> accounting "Передає акти витрат"
        notification -> technician "Доставляє наряди й нагадування"
        notification -> dispatcher "Доставляє тривоги про несправність ДГУ"

        // ---------------- Рівень 2 — контейнери
        dispatcher -> web "Контролює живлення, змінює пороги SoC" "HTTPS"
        technician -> web "Підтверджує або відхиляє пуск ДГУ" "HTTPS"
        head -> web "Вносить ціну пального, переглядає звіт" "HTTPS"
        accountant -> web "Отримує звіти й акти витрат" "HTTPS"
        resident -> web "Переглядає статус живлення" "HTTPS"
        web -> api "Викликає API з токеном доступу" "JSON/HTTPS"
        api -> db "Читає статус, зберігає пороги, наряди й облік" "SQL (TDS)"
        api -> automation "Передає підтвердження наряду й нові пороги" "gRPC/HTTP2"
        api -> accounting "Передає акт витрат" "CSV/HTTPS"
        automation -> db "Зберігає телеметрію, команди, наряди й сесії" "SQL (TDS)"
        automation -> equipment "Опитує телеметрію, керує контакторами й інверторами" "Modbus TCP / RTU (RS-485)"
        automation -> dguController "Читає параметри двигуна, подає команди пуску й перемикання" "Modbus TCP"
        automation -> osr "Запитує графік черги будинку" "JSON/HTTPS"
        automation -> notification "Надсилає наряди й тривоги" "JSON/HTTPS" "Async"

        // ---------------- Рівень 3 — компоненти Сервісу автоматики
        api -> commandEndpoint "Передає підтвердження наряду й нові пороги" "gRPC/HTTP2"
        commandEndpoint -> dguControl "Передає підтвердження готовності (UC-06, крок 5)"
        commandEndpoint -> loadShedding "Сповіщає про зміну порогів (QR-08)"
        scheduler -> loadShedding "Запускає цикл телеметрії й відсікання"
        scheduler -> forecast "Запускає синхронізацію графіка й прогноз"
        loadShedding -> equipmentAdapter "Читає SoC, подає команди контакторам"
        loadShedding -> dguControl "Ініціює живлення від ДГУ при SoC ≤ 15 %"
        loadShedding -> repositories "Зберігає вимірювання й команди комутації"
        dguControl -> dguAdapter "Читає параметри двигуна, пускає й перемикає ДГУ"
        dguControl -> repositories "Читає регламент і пальне, зберігає наряд і сесію"
        dguControl -> notificationAdapter "Передає наряд і тривоги" "" "Async"
        forecast -> osrClient "Отримує графік відключень"
        forecast -> equipmentAdapter "Задає режим прискореного заряду АКБ"
        forecast -> repositories "Зберігає вікна відключень і прогнози"
        repositories -> db "Читає й записує дані" "SQL (TDS)"
        equipmentAdapter -> equipment "Читає й записує регістри" "Modbus TCP / RTU (RS-485)"
        dguAdapter -> dguController "Читає й записує регістри" "Modbus TCP"
        osrClient -> osr "Запитує графік черги будинку" "JSON/HTTPS"
        notificationAdapter -> notification "Надсилає повідомлення" "JSON/HTTPS" "Async"

        // ---------------- Розгортання
        prod = deploymentEnvironment "Production" {
            deploymentNode "Пристрій користувача" "" "ПК або смартфон, веб-браузер" {
                webInstance = containerInstance web
            }
            deploymentNode "Хмарна інфраструктура" "" "Cloudflare" {
                tunnel = infrastructureNode "Тунель доступу" "Публікує сайт без відкритих вхідних портів, TLS 1.3 (QR-04)" "Cloudflare Tunnel"
                backupStorage = infrastructureNode "Сховище резервних копій" "Щоденні зашифровані копії бази даних (CON-04)" "Cloudflare R2 (S3 API)"
            }
            deploymentNode "Електрощитова будинку" "" "Шафа автоматики, живлення від ДБЖ" {
                deploymentNode "Промисловий ПК" "" "Ubuntu Server 24.04 LTS, Docker Engine, апаратний watchdog" {
                    proxy = infrastructureNode "Зворотний проксі" "Роздає файли SPA, маршрутизує запити /api" "nginx"
                    apiInstance = containerInstance api
                    automationInstance = containerInstance automation
                    deploymentNode "СКБД" "" "SQL Server 2022 Express (Linux-контейнер)" {
                        dbInstance = containerInstance db
                    }
                }
            }
        }
        webInstance -> tunnel "Завантажує SPA й надсилає запити до API" "HTTPS, порт 443"
        tunnel -> proxy "Передає запити через вихідний тунель" "HTTPS (cloudflared)"
        proxy -> apiInstance "Передає запити до API" "HTTP, порт 8080"
        dbInstance -> backupStorage "Передає зашифровану резервну копію" "HTTPS (S3 API)"
    }

    views {
        properties {
            "structurizr.metadata" "false"
        }

        systemContext ed "Context" "Діаграма системного контексту ІС диспетчеризації енергозабезпечення" {
            title "Діаграма системного контексту — ІС диспетчеризації енергозабезпечення"
            include *
        }

        container ed "Containers" "Діаграма контейнерів ІС диспетчеризації енергозабезпечення" {
            title "Діаграма контейнерів — ІС диспетчеризації енергозабезпечення"
            include *
        }

        component automation "Components" "Діаграма компонентів контейнера «Сервіс автоматики»" {
            title "Діаграма компонентів — контейнер «Сервіс автоматики»"
            include *
            // зв'язок сервера застосунку з БД показано на діаграмі контейнерів
            exclude "api -> db"
        }

        dynamic ed "UC06" "Динамічна діаграма UC-06 «Забезпечити живлення від ДГУ»" {
            title "Динамічна діаграма — UC-06 «Забезпечити живлення від ДГУ»"
            automation -> equipment "Фіксує SoC ≤ 15 % під час опитування АКБ"
            automation -> db "Читає рівень пального й регламент ДГУ"
            automation -> dguController "Читає параметри двигуна"
            automation -> db "Зберігає наряд на пуск зі станом «новий»"
            automation -> notification "Передає наряд черговому техніку"
            notification -> technician "Доставляє наряд"
            technician -> web "Підтверджує готовність ДГУ після огляду"
            web -> api "Надсилає підтвердження наряду"
            api -> automation "Передає підтвердження готовності"
            automation -> dguController "Подає команду пуску, після прогріву перемикає навантаження"
            automation -> db "Відкриває сесію генерації, фіксує момент переведення"
        }

        deployment ed prod "Deployment" "Діаграма розгортання, середовище Production" {
            title "Діаграма розгортання — середовище Production"
            include *
            exclude relationship==webInstance->apiInstance
        }

        styles {
            element "Element" {
                color #000000
                stroke #000000
                fontSize 34
                width 520
                height 360
            }
            element "Boundary" {
                fontSize 30
            }
            element "Diagram:Title" {
                fontSize 44
            }
            element "Diagram:Description" {
                fontSize 30
            }
            element "Person" {
                shape Person
                background #ffffff
                width 520
                height 500
            }
            element "Software System" {
                background #cfe2f3
                stroke #1f5f99
            }
            element "External" {
                background #ffffff
                stroke #555555
                border dashed
            }
            element "Container" {
                background #cfe2f3
                stroke #1f5f99
            }
            element "Browser" {
                shape WebBrowser
            }
            element "Database" {
                shape Cylinder
            }
            element "Component" {
                background #e8f1fa
                stroke #1f5f99
            }
            element "Infrastructure Node" {
                background #f2f2f2
                stroke #555555
            }
            element "Deployment Node" {
                background #ffffff
                stroke #555555
            }
            element "Group" {
                color #1f5f99
                stroke #1f5f99
                fontSize 30
            }
            relationship "Relationship" {
                color #333333
                style dashed
                fontSize 28
            }
            relationship "Async" {
                style dotted
            }
        }
    }
}
