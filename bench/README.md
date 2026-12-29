# Kufar Monitor — эксперимент Ozon и Wildberries

Это отдельный снимок модулей этапа 16. Приложение в корне репозитория не подключает их. Разница с локальным этапом 15 сохранена в safe16/changes.patch. Для тестов включены зависимости onliner_positions.py и photo_series.py.

Из каталога bench в Git Bash с установленными зависимостями проекта запустите

    PYTHONPATH=.. python -m unittest test_marketplaces test_storefront16

Сценарии bench16.py, suite16.py и safe16/sample.py предназначены для полной локальной копии bench. Не используйте suite16.py в этом сокращённом снимке для проверки всего приложения. В Git не включены базы, данные прошлых этапов, журналы и окружение Playwright. Для safe16/probe.cjs использовались playwright-core 1.66.1 в safe16/runtime и Chromium Headless Shell 1234 на Windows. Результаты и ограничения описаны в safe16/REPORT.md.
