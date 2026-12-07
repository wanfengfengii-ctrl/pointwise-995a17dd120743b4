from lesson.session import BusinessError
from view.receipts import find_comparison, find_open_comparison, list_lesson_comparisons, save_resolution
from view.recovery import reconcile_release
from view.switch import terminate_active_switch


def close_comparison(db, stations, exchange, comparison_id):
    receipt = find_comparison(db, comparison_id)
    if receipt is None:
        raise BusinessError(404, 'unknown_comparison', '未知对照号')
    if receipt.status == 'open':
        with db:
            receipt = save_resolution(db, receipt, 'ended')
            terminate_active_switch(db, receipt.request.attempt)
    reconcile_release(db, stations, exchange, receipt)
    return receipt


def settle_lesson_custody(db, stations, exchange, lesson):
    if find_open_comparison(db, lesson) is not None:
        return False
    receipts = list_lesson_comparisons(db, lesson)
    with db:
        ended = [save_resolution(db, receipt, 'ended') if receipt.status == 'pending' else receipt
                 for receipt in receipts]
    results = [reconcile_release(db, stations, exchange, receipt) for receipt in ended]
    return all(results)
