import json
from typing import Any

import requests


def run_query() -> None:
    """POST the SQL payload and print a readable response."""
    url = "https://test-tools.feihua100.com/tools/api/v1/datart/query"
    sql = "select t2.* from feihua_wechat_message.we_message_storage t1 join feihua_stat.dwd_mg_user_camp_class_attend_record_v2 t2 on t1.uid=t2.uid and t1.adviser_id=t2.adviser_id where t1.created_time>='2025-11-18' limit 10"

    response = requests.post(
        url,
        data={"sql": sql},
        timeout=30,
    )
    response.raise_for_status()

    try:
        payload: Any = response.json()
    except requests.JSONDecodeError:
        print("Response is not JSON:")
        print(response.text)
        return

    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run_query()
