import os
from typing import Any, Dict, List

import requests


SQL_API_URL = "https://test-tools.feihua100.com/tools/api/v1/datart/query"
DATE_SINCE = os.environ.get("AUDIO_CHECK_SINCE", "2025-11-01")
SAMPLE_SIZE = int(os.environ.get("AUDIO_CHECK_SAMPLE", "1000"))
MISSING_SAMPLE_LIMIT = 20


def run_sql(sql: str) -> List[Dict[str, Any]]:
    print("执行 SQL：")
    print(sql.strip())
    resp = requests.post(SQL_API_URL, data={"sql": sql}, timeout=60)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success"):
        raise RuntimeError(f"SQL failed: {payload}")
    return payload.get("data", {}).get("records", [])


def main() -> None:
    sample_sql = f"""
    SELECT
        id,
        uid,
        adviser_id,
        msg_type,
        created_time,
        audio_url,
        audio_text
    FROM feihua_wechat_message.we_message_storage
    WHERE created_time >= '{DATE_SINCE}'
    LIMIT {SAMPLE_SIZE}
    """
    records = run_sql(sample_sql)

    total = len(records)
    text_count = sum(1 for r in records if r.get("msg_type") == 1)
    voice_records = [r for r in records if r.get("msg_type") == 34]
    voice_count = len(voice_records)
    voice_missing = [
        r
        for r in voice_records
        if not r.get("audio_text") or str(r.get("audio_text")).strip() == ""
    ]
    missing_count = len(voice_missing)

    print(f"抽样范围：created_time >= {DATE_SINCE}")
    print(f"抽样总数：{total}")
    print(f"文本消息数 (msg_type=1)：{text_count}")
    print(f"语音消息数 (msg_type=34)：{voice_count}")
    print(f"语音缺失ASR数：{missing_count}")
    if voice_count:
        ratio = missing_count / voice_count * 100
        print(f"语音缺失占比：{ratio:.2f}%")

    print(f"\n缺失ASR样本（最多 {MISSING_SAMPLE_LIMIT} 条）：")
    for row in voice_missing[:MISSING_SAMPLE_LIMIT]:
        print(
            f"id={row.get('id')} | uid={row.get('uid')} | adviser_id={row.get('adviser_id')} "
            f"| time={row.get('created_time')} | audio_url={row.get('audio_url')}"
        )


if __name__ == "__main__":
    main()
