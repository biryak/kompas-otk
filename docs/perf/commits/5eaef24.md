# 5eaef24 — perf 8b39e08 P3 (view_capture fit)

Уровень 0: 622 passed, 1 skipped. P3 закрыт: `_fit_hide_aux` заполняет словарь вызывающего (`hidden[attr] = False` перед `setattr`), `finally` возвращает всё, что успели переключить, даже при сбое на втором переключателе. Число COM-вызовов не изменилось.
