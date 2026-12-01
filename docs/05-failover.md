# 05. Failover и failback

[На главную](../README.md) · [Резервирование](04-restic.md)

## 5.1. Штатный и аварийный режимы

```mermaid
flowchart LR
    subgraph NORMAL["Штатный режим"]
        R1["Rhea / NPM"] --> M1["Methida · Web/API"]
        M1 --> P1[("Methida · RW")]
        P1 -->|WAL| N1[("Nyx · RO")]
        N1 --- C1["Web/API · cold standby"]
    end
    subgraph DR["После успешного сервисного failover"]
        R2["Rhea / NPM"] --> N2["Nyx · Web/API"]
        N2 --> P2[("Nyx · единственный RW")]
        M2["Methida · старый стек остановлен / fenced"]
    end
    NORMAL -. проверенный переход .-> DR
    classDef primary fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef reserve fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef off fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    class M1,P1 primary
    class N2,P2 reserve
    class M2 off
```

Правая часть — целевое состояние после выполнения всех проверок, а не утверждение, что переключение уже выполнено.

## 5.2. Сервисный failover Methida → Nyx

```mermaid
flowchart TD
    A["Preflight: роли, образы, uploads, HTTPS"] --> B{"Проверки пройдены?"}
    B -->|Нет| X["BLOCK · остановить переход"]
    B -->|Да| C["Заблокировать deploy и автозапуск старого стека"]
    C --> D["Остановить основной стек по зависимостям"]
    D --> E["Финальная синхронизация uploads после остановки записи"]
    E --> F{"PGAF: Nyx единственный writer, старый узел demoted?"}
    F -->|Нет| X
    F -->|Да| G["Запустить резервный Web/API на Nyx"]
    G --> H{"Backend и healthchecks успешны?"}
    H -->|Нет| X
    H -->|Да| I["Изменить только маршруты Anna в NPM на Rhea"]
    I --> J["Внешний HTTPS, Web/API, тест записи с ROLLBACK"]
    J --> K{"Итоговая проверка успешна?"}
    K -->|Да| L["Nyx обслуживает приложение"]
    K -->|Нет| X
    X --> M["Сохранить состояние / безопасный failback"]
    classDef stop fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef ok fill:#dcfce7,stroke:#16a34a,color:#14532d
    class X stop
    class L ok
```

Это сервисное fencing с остановкой контейнеров и блокировкой перезапуска, не независимое provider-level fencing. Calendar Bot не входит в резервный стек. Мониторинг и логи остаются на Rhea.

## 5.3. Failback Nyx → Methida

```mermaid
flowchart TD
    A["Nyx обслуживает приложение"] --> B["Остановить резервный Web/API"]
    B --> C["Сверить полный набор uploads по SHA256"]
    C --> D{"Данные совпадают?"}
    D -->|Нет| X["BLOCK до безопасной обратной синхронизации"]
    D -->|Да| E["Rejoin Methida в PGAF"]
    E --> F{"Здоровье обоих узлов, LSN и timeline согласованы?"}
    F -->|Нет| X
    F -->|Да| G["Штатный switchover на Methida"]
    G --> H["Восстановить основной Web/API"]
    H --> I["Вернуть маршруты NPM"]
    I --> J["Восстановить restart policies и таймеры"]
    J --> K["Проверить HTTPS, backend, роли, WAL"]
```

При изменении uploads на резервной площадке автоматический возврат блокируется. Записи в БД на Nyx требуют корректного rejoin и догоняющей репликации; сохранность нельзя выводить только из healthcheck.

## 5.4. Независимый отказ Rhea — DNS failover

```mermaid
flowchart TD
    A["Основной HTTPS через Rhea"] --> B{"Пограничный узел недоступен?"}
    B -->|Нет| A
    B -->|Да| C["Проверить резервный reverse proxy Nyx"]
    C --> D{"Backend, DNS и TLS готовы?"}
    D -->|Нет| X["BLOCK · восстановление основного входа"]
    D -->|Да| E["Резервное имя или разрешённое DNS-переключение"]
    E --> F["Учесть TTL и кеши резолверов"]
    F --> G["Проверить HTTPS с независимой точки"]
    G --> H["Восстановить основной вход и выполнить failback"]
```

Резервный proxy и DNS — независимый механизм; наличие резервного поддомена само по себе не переключает основной домен. Автоматический DNS failover и сквозной публичный результат не подтверждены.

## 5.5. Полная потеря VPS Methida

```mermaid
flowchart TD
    A["Methida недоступна на уровне VPS"] --> B["Независимая проверка состояния и изоляции"]
    B --> C{"Старый writer гарантированно fenced?"}
    C -->|Нет| X["BLOCK · не форсировать takeover"]
    C -->|Да| D["Проверить PGAF и доступность WAL"]
    D --> E["Активировать единственный writer и резервный Web/API"]
    E --> F["Переключить вход и проверить данные"]
    F --> G["Измерить фактическое время и потерю данных"]
```

Это отдельный DR-сценарий. На 01.12 provider-level fencing и полное переключение при потере VPS не подтверждены.
