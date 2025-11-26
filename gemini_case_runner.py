import json
import os
import textwrap
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import pymysql
import requests


SQL_API_URL = "https://test-tools.feihua100.com/tools/api/v1/datart/query"
ATTEND_PERIOD_DATE = "2025-11-06"
TEACHER_NAMES = ["邱溪粤", "张洁"]
CASES_PER_TEACHER = 200
TARGET_CASES_WITH_CALLS = 5
GEMINI_API_URL = "https://llm.baijia.com/v1/chat/completions"
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_MAX_TOKENS = 10000
MODEL_VERSION = GEMINI_MODEL
MYSQL_DEFAULTS = {
    "host": "10.252.73.44",
    "port": 3306,
    "user": "root",
    "password": "root123",
    "database": "anas",
}
DEFAULT_STATUS_VALUES = {"成功", "未回应", "未提及"}
INTENTION_STATUS_VALUES = {"正向", "负向", "未回应", "未提及"}
ANALYSIS_FIELDS = [
    "english_foundation",
    "needs",
    "purchase_power",
    "intention",
    "decision_maker",
]
FIELD_STATUS_MAP = {
    "intention": INTENTION_STATUS_VALUES,
}
POST_CHILD_STATUS = {"非常喜欢", "一般喜欢", "不喜欢", "未提及"}
POST_PARENT_STATUS = {"非常满意", "一般满意", "不满意", "未提及"}
POST_PLAN_STATUS = {"详细", "粗略", "未提及"}
UPSERT_SQL = """
INSERT INTO requirement_analysis (
    attend_period,
    adviser_id,
    adviser_name,
    uid,
    nickname,
    english_foundation_status,
    english_foundation_summary,
    english_foundation_evidence,
    needs_status,
    needs_summary,
    needs_evidence,
    purchase_power_status,
    purchase_power_summary,
    purchase_power_evidence,
    intention_status,
    intention_summary,
    intention_evidence,
    decision_maker_status,
    decision_maker_summary,
    decision_maker_evidence,
    other_info,
    model_version
) VALUES (
    %(attend_period)s,
    %(adviser_id)s,
    %(adviser_name)s,
    %(uid)s,
    %(nickname)s,
    %(english_foundation_status)s,
    %(english_foundation_summary)s,
    %(english_foundation_evidence)s,
    %(needs_status)s,
    %(needs_summary)s,
    %(needs_evidence)s,
    %(purchase_power_status)s,
    %(purchase_power_summary)s,
    %(purchase_power_evidence)s,
    %(intention_status)s,
    %(intention_summary)s,
    %(intention_evidence)s,
    %(decision_maker_status)s,
    %(decision_maker_summary)s,
    %(decision_maker_evidence)s,
    %(other_info)s,
    %(model_version)s
)
ON DUPLICATE KEY UPDATE
    adviser_name = VALUES(adviser_name),
    nickname = VALUES(nickname),
    english_foundation_status = VALUES(english_foundation_status),
    english_foundation_summary = VALUES(english_foundation_summary),
    english_foundation_evidence = VALUES(english_foundation_evidence),
    needs_status = VALUES(needs_status),
    needs_summary = VALUES(needs_summary),
    needs_evidence = VALUES(needs_evidence),
    purchase_power_status = VALUES(purchase_power_status),
    purchase_power_summary = VALUES(purchase_power_summary),
    purchase_power_evidence = VALUES(purchase_power_evidence),
    intention_status = VALUES(intention_status),
    intention_summary = VALUES(intention_summary),
    intention_evidence = VALUES(intention_evidence),
    decision_maker_status = VALUES(decision_maker_status),
    decision_maker_summary = VALUES(decision_maker_summary),
    decision_maker_evidence = VALUES(decision_maker_evidence),
    other_info = VALUES(other_info),
    model_version = VALUES(model_version);
"""


@dataclass
class LeadCase:
    uid: str
    adviser_id: int
    teacher_name: str
    attend_time: Optional[str]
    attend_period: str
    class_name: str
    case_id: int
    nickname: str = ""


@dataclass
class CallRecord:
    call_time: str
    call_url: str
    call_duration: int


@dataclass
class WechatMessage:
    created_time: str
    sender_label: str
    sender_detail: str
    message_type: str
    content: str


def sql_escape(value: str) -> str:
    return value.replace("'", "''")


def run_sql(sql: str) -> List[Dict[str, Any]]:
    resp = requests.post(SQL_API_URL, data={"sql": sql}, timeout=60)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success"):
        raise RuntimeError(f"SQL failed: {payload}")
    records = payload.get("data", {}).get("records", [])
    return records


def get_mysql_config() -> Dict[str, Any]:
    return {
        "host": os.environ.get("ANAS_DB_HOST", MYSQL_DEFAULTS["host"]),
        "port": int(os.environ.get("ANAS_DB_PORT", MYSQL_DEFAULTS["port"])),
        "user": os.environ.get("ANAS_DB_USER", MYSQL_DEFAULTS["user"]),
        "password": os.environ.get("ANAS_DB_PASSWORD", MYSQL_DEFAULTS["password"]),
        "database": os.environ.get("ANAS_DB_NAME", MYSQL_DEFAULTS["database"]),
    }


@contextmanager
def mysql_connection() -> Iterator[pymysql.connections.Connection]:
    config = get_mysql_config()
    conn = pymysql.connect(
        host=config["host"],
        port=config["port"],
        user=config["user"],
        password=config["password"],
        database=config["database"],
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        yield conn
    finally:
        conn.close()


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value or value.startswith("1970-01-01"):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def compute_pre_window(attend_time_str: Optional[str], attend_period_str: str) -> Tuple[Optional[str], str]:
    attend_period_dt = parse_dt(attend_period_str)
    if attend_period_dt is None:
        raise ValueError(f"Invalid attend_period: {attend_period_str}")
    # End at the day before class starts, 23:59:59
    end_dt = datetime.combine(
        (attend_period_dt - timedelta(days=1)).date(), dt_time(23, 59, 59)
    )
    window_end = end_dt.strftime("%Y-%m-%d %H:%M:%S")

    attend_time_dt = parse_dt(attend_time_str)
    if attend_time_dt is None:
        return None, window_end

    start_dt = datetime.combine(attend_time_dt.date(), dt_time(0, 0, 0))
    window_start = start_dt.strftime("%Y-%m-%d %H:%M:%S")
    return window_start, window_end


def compute_post_window(attend_period_str: str) -> Tuple[str, str]:
    attend_period_dt = parse_dt(attend_period_str)
    if attend_period_dt is None:
        raise ValueError(f"Invalid attend_period: {attend_period_str}")
    start_dt = datetime.combine(attend_period_dt.date(), dt_time(0, 0, 0))
    end_dt = datetime.combine(
        (attend_period_dt + timedelta(days=2)).date(), dt_time(23, 59, 59)
    )
    return start_dt.strftime("%Y-%m-%d %H:%M:%S"), end_dt.strftime("%Y-%m-%d %H:%M:%S")


def fetch_leads() -> Dict[str, List[LeadCase]]:
    cases: Dict[str, List[LeadCase]] = {}
    for teacher in TEACHER_NAMES:
        sql = textwrap.dedent(
            f"""
            SELECT
                record.id,
                record.uid,
                record.adviser_id,
                record.teacher_name,
                record.attend_time,
                record.attend_period,
                record.class_name,
                COALESCE(userinfo.nickname, '') AS nickname
            FROM feihua_stat.dwd_mg_user_camp_class_attend_record_v2 AS record
            LEFT JOIN feihua_gx.mg_user AS userinfo
              ON userinfo.uid = record.uid
            WHERE DATE(record.attend_period) = '{ATTEND_PERIOD_DATE}'
              AND record.teacher_name = '{sql_escape(teacher)}'
            ORDER BY record.id
            LIMIT {CASES_PER_TEACHER}
            """
        ).strip()
        records = run_sql(sql)
        cases[teacher] = [
            LeadCase(
                uid=str(rec.get("uid", "")),
                adviser_id=int(rec.get("adviser_id", 0)),
                teacher_name=str(rec.get("teacher_name", "")),
                attend_time=rec.get("attend_time"),
                attend_period=rec.get("attend_period"),
                class_name=str(rec.get("class_name", "")),
                case_id=int(rec.get("id", 0)),
                nickname=str(rec.get("nickname", "") or ""),
            )
            for rec in records
        ]
    return cases


def safe_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def fetch_calls(uid: str, adviser_id: int, window_start: Optional[str], window_end: str) -> List[CallRecord]:
    conditions = [f"uid = '{sql_escape(uid)}'", f"adviser_id = {adviser_id}", "call_url IS NOT NULL", "call_url <> ''"]
    if window_start:
        conditions.append(f"call_time >= '{window_start}'")
    conditions.append(f"call_time <= '{window_end}'")
    condition_sql = " AND ".join(conditions)
    sql = textwrap.dedent(
        f"""
        SELECT call_time, call_url, call_duration
        FROM feihua_crm.crm_call_message_record
        WHERE {condition_sql}
        ORDER BY call_time
        """
    ).strip()
    records = run_sql(sql)
    results: List[CallRecord] = []
    for rec in records:
        call_url = rec.get("call_url")
        if not call_url:
            continue
        duration = safe_int(rec.get("call_duration")) or 0
        results.append(
            CallRecord(
                call_time=rec.get("call_time", ""),
                call_url=call_url,
                call_duration=duration,
            )
        )
    return results


def determine_sender(send_user_role: Optional[int], robot_type: Optional[int]) -> Tuple[str, str]:
    role = safe_int(send_user_role) or 0
    robot = safe_int(robot_type) or 0
    if robot != 0:
        return "系统", "系统发送"
    if role == 1:
        return "老师", "老师发送"
    if role == 2:
        return "家长", "家长发送"
    return "未知", "未知发送方"


def extract_message_content(msg_type: Optional[int], message_body: Any, audio_text: Optional[str]) -> Optional[str]:
    msg_type_val = safe_int(msg_type)
    if msg_type_val == 1:
        if isinstance(message_body, dict):
            return str(message_body.get("content") or "").strip() or None
        if isinstance(message_body, str):
            try:
                parsed = json.loads(message_body)
            except json.JSONDecodeError:
                return message_body.strip() or None
            return str(parsed.get("content") or "").strip() or None
        return None
    if msg_type_val == 34:
        text = (audio_text or "").strip()
        return text or None
    return None


def fetch_wechat_messages(uid: str, adviser_id: int, window_start: Optional[str], window_end: str) -> List[WechatMessage]:
    conditions = [f"uid = '{sql_escape(uid)}'", f"adviser_id = {adviser_id}"]
    if window_start:
        conditions.append(f"created_time >= '{window_start}'")
    conditions.append(f"created_time <= '{window_end}'")
    condition_sql = " AND ".join(conditions)
    sql = textwrap.dedent(
        f"""
        SELECT created_time,
               send_user_role,
               robot_type,
               msg_type,
               message_body,
               audio_text
        FROM feihua_wechat_message.we_message_storage
        WHERE {condition_sql}
        ORDER BY created_time
        """
    ).strip()
    records = run_sql(sql)
    messages: List[WechatMessage] = []
    for rec in records:
        msg_type = safe_int(rec.get("msg_type"))
        content = extract_message_content(msg_type, rec.get("message_body"), rec.get("audio_text"))
        if not content:
            continue
        sender_label, sender_detail = determine_sender(rec.get("send_user_role"), rec.get("robot_type"))
        msg_kind = "文本" if msg_type == 1 else "语音转文字"
        messages.append(
            WechatMessage(
                created_time=rec.get("created_time", ""),
                sender_label=sender_label,
                sender_detail=sender_detail,
                message_type=msg_kind,
                content=content,
            )
        )
    return messages


def normalize_analysis_block(field: str, block: Optional[Dict[str, Any]]) -> Tuple[str, str, str]:
    if not isinstance(block, dict):
        return "未提及", "", ""
    status = str(block.get("status") or "").strip()
    allowed_status_values = FIELD_STATUS_MAP.get(field, DEFAULT_STATUS_VALUES)
    if status not in allowed_status_values:
        status = "未提及"
    summary = str(block.get("summary") or "").strip()
    evidence = str(block.get("evidence") or "").strip()
    if status == "未提及":
        summary = ""
        evidence = ""
    return status, summary, evidence


def coerce_other_info(other_value: Any) -> str:
    if isinstance(other_value, list):
        entries = [str(item).strip() for item in other_value if str(item).strip()]
        return "\n".join(entries)
    if isinstance(other_value, str):
        return other_value.strip()
    return ""


def build_analysis_row(case: LeadCase, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    analysis_section = payload.get("analysis")
    if not isinstance(analysis_section, dict):
        return None

    row: Dict[str, Any] = {
        "attend_period": case.attend_period,
        "adviser_id": case.adviser_id,
        "adviser_name": case.teacher_name,
        "uid": case.uid,
        "nickname": case.nickname or "",
        "other_info": coerce_other_info(analysis_section.get("other")),
        "model_version": MODEL_VERSION,
    }

    for field in ANALYSIS_FIELDS:
        status, summary, evidence = normalize_analysis_block(field, analysis_section.get(field))
        row[f"{field}_status"] = status
        row[f"{field}_summary"] = summary
        row[f"{field}_evidence"] = evidence

    return row


def upsert_analysis_record(conn: pymysql.connections.Connection, row: Dict[str, Any]) -> None:
    with conn.cursor() as cursor:
        cursor.execute(UPSERT_SQL, row)


def build_pre_prompt(
    case: LeadCase,
    window_start: Optional[str],
    window_end: str,
    calls: Sequence[CallRecord],
    messages: Sequence[WechatMessage],
) -> str:
    window_start_text = window_start or "无明确领取时间（按开课前所有沟通）"
    header = textwrap.dedent(
        f"""
        任务背景：
        你是在线教育销售质检分析师，负责评估销售顾问的“挖需”动作质态。挖需时间段限定在领取体验课后至开课日，需识别以下字段：英语基础（曾经学习经历、家长评价）、需求（兴趣/口语/绘本阅读/校内衔接提升等）、消费能力（是否有其他兴趣班支出）、意向（是否有长期课程的打算-即加入长期班系统学习）、决策人（负责孩子学习的角色）、其他（用户相关其他任何重要信息）。请理解老师和家长之间的沟通语境，系统/机器人消息也需纳入参考。

        分析目标：
        针对下述线索的电话录音与微信会话，提取上述要素，输出 JSON（仅 JSON）。需要为每个要素的 status 字段使用固定取值：
        - “未提及”：顾问从未询问或提及该要素。
        - “未回应”：顾问有发起提问或描述，但家长没有明确回应/回答。
        - “成功”：已得到明确的用户反馈或信息复述（仅适用于除意向外的字段）。
        - 意向字段需使用“正向/负向/未回应/未提及”四类，表示家长对正式课的态度。
        无法判断时，status 使用“未提及”。
        {{
          "uid": "string",
          "adviser_name": "string",
          "time_window": "string",
          "analysis": {{
            "english_foundation": {{"status": "成功/未回应/未提及", "summary": "string", "evidence": "string"}},
            "needs": {{"status": "成功/未回应/未提及", "summary": "string", "evidence": "string"}},
            "purchase_power": {{"status": "成功/未回应/未提及", "summary": "string", "evidence": "string"}},
            "intention": {{"status": "正向/负向/未回应/未提及", "summary": "string", "evidence": "string"}},
            "decision_maker": {{"status": "成功/未回应/未提及", "summary": "string", "evidence": "string"}},
            "other": ["string", "..."]
          }}
        }}
        若 status 为“未提及”，请保持 summary/evidence 为空；其余情况需简要描述，并引用具体话术作为 evidence。

        线索信息：
        - 顾问：{case.teacher_name} (adviser_id={case.adviser_id})
        - 线索UID：{case.uid}
        - 班级：{case.class_name}
        - 挖需时间范围：{window_start_text} 至 {window_end}
        """
    ).strip()

    wechat_section = ["【微信会话 - 时间升序】"]
    if messages:
        for idx, msg in enumerate(messages, 1):
            wechat_section.append(
                f"{idx}. 时间：{msg.created_time}，发送方：{msg.sender_label}（{msg.sender_detail}），类型：{msg.message_type}，内容：{msg.content}"
            )
    else:
        wechat_section.append("（无会话记录）")

    call_section = ["【电话外呼 - 对应音频请参考下方 video_url 列表】"]
    if calls:
        for idx, call in enumerate(calls, 1):
            call_section.append(
                f"{idx}. 拨打时间：{call.call_time}，时长：{call.call_duration}秒，音频文件索引：video_url[{idx}]"
            )
    else:
        call_section.append("（无电话记录）")

    parts = [header, "\n".join(wechat_section), "\n".join(call_section)]
    return "\n\n".join(parts)


def build_post_prompt(
    case: LeadCase,
    window_start: str,
    window_end: str,
    calls: Sequence[CallRecord],
    messages: Sequence[WechatMessage],
) -> str:
    header = textwrap.dedent(
        f"""
        任务背景：
        你需要对开课当天至课后第三天内的顾问与家长沟通进行分析，重点识别孩子对课程的喜爱程度、家长的满意度，以及顾问是否给出了个性化的诊断/规划。请综合电话语音与微信消息，注意区分老师/家长/系统身份。

        分析目标：
        输出 JSON（仅 JSON），字段要求如下：
        - child_preference.status 取值：非常喜欢/一般喜欢/不喜欢/未提及
        - parent_satisfaction.status 取值：非常满意/一般满意/不满意/未提及
        - personalized_plan.status 取值：详细/粗略/未提及
        若 status 为“未提及”可留空 summary/evidence，否则 summary 需概述结论，evidence 引用原话。
        {{
          "uid": "string",
          "adviser_name": "string",
          "time_window": "string",
          "post_class_analysis": {{
            "child_preference": {{"status": "...", "summary": "string", "evidence": "string"}},
            "parent_satisfaction": {{"status": "...", "summary": "string", "evidence": "string"}},
            "personalized_plan": {{"status": "...", "summary": "string", "evidence": "string"}}
          }}
        }}

        线索信息：
        - 顾问：{case.teacher_name} (adviser_id={case.adviser_id})
        - 线索UID：{case.uid}
        - 班级：{case.class_name}
        - 课后分析时间范围：{window_start} 至 {window_end}
        """
    ).strip()

    wechat_section = ["【课后微信会话 - 时间升序】"]
    if messages:
        for idx, msg in enumerate(messages, 1):
            wechat_section.append(
                f"{idx}. 时间：{msg.created_time}，发送方：{msg.sender_label}（{msg.sender_detail}），类型：{msg.message_type}，内容：{msg.content}"
            )
    else:
        wechat_section.append("（无会话记录）")

    call_section = ["【课后电话外呼 - 音频见下方 video_url】"]
    if calls:
        for idx, call in enumerate(calls, 1):
            call_section.append(
                f"{idx}. 拨打时间：{call.call_time}，时长：{call.call_duration}秒，音频文件索引：video_url[{idx}]"
            )
    else:
        call_section.append("（无电话记录）")

    return "\n\n".join([header, "\n".join(wechat_section), "\n".join(call_section)])


def call_gemini(prompt_text: str, calls: Sequence[CallRecord], api_key: str) -> str:
    contents: List[Dict[str, Any]] = [{"type": "text", "text": prompt_text}]
    for call in calls:
        contents.append(
            {
                "type": "video_url",
                "video_url": {
                    "url": call.call_url,
                },
            }
        )
    payload = {
        "model": GEMINI_MODEL,
        "max_tokens": GEMINI_MAX_TOKENS,
        "messages": [
            {
                "role": "user",
                "content": contents,
            }
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "sana-codex-agent/1.0",
    }

    resp = requests.post(GEMINI_API_URL, headers=headers, json=payload, timeout=180)
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"No choices in Gemini response: {data}")

    choice = choices[0]
    message_obj = choice.get("message") or {}
    content_field = message_obj.get("content")

    if isinstance(content_field, str):
        return content_field.strip()
    if isinstance(content_field, list):
        text_segments: List[str] = []
        for item in content_field:
            if isinstance(item, dict) and item.get("type") == "text":
                text_segments.append(str(item.get("text") or ""))
        if text_segments:
            return "".join(text_segments).strip()

    text_value = message_obj.get("text")
    if isinstance(text_value, str):
        return text_value.strip()

    direct_text = choice.get("text")
    if isinstance(direct_text, str):
        return direct_text.strip()

    raise RuntimeError(f"Unexpected Gemini response format: {data}")


def print_long_text(title: str, text: str, chunk_size: int = 1500) -> None:
    print(title)
    if not text:
        print("(空响应)")
        return
    if len(text) <= chunk_size:
        print(text)
        return
    chunk_index = 1
    for idx in range(0, len(text), chunk_size):
        chunk = text[idx : idx + chunk_size]
        print(f"[{chunk_index}] {chunk}")
        chunk_index += 1


def extract_json_blob(text: str) -> Optional[Any]:
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        newline_index = stripped.find("\n")
        if newline_index != -1:
            stripped = stripped[newline_index + 1 :]
        if stripped.endswith("```"):
            stripped = stripped[: -3]
    stripped = stripped.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def run_post_class_analysis(case: LeadCase, api_key: str) -> None:
    try:
        window_start, window_end = compute_post_window(case.attend_period)
    except ValueError as exc:
        print(f"课后窗口计算失败：{exc}")
        return

    calls = fetch_calls(case.uid, case.adviser_id, window_start, window_end)
    messages = fetch_wechat_messages(case.uid, case.adviser_id, window_start, window_end)
    if not calls and not messages:
        print("课后窗口无沟通记录，跳过课后分析。")
        return

    prompt_text = build_post_prompt(case, window_start, window_end, calls, messages)
    print("--- 课后回访分析 ---")
    print("课后Prompt内容：")
    print(prompt_text)

    if calls:
        print("课后电话音频URL：")
        for idx, call in enumerate(calls, 1):
            print(f"  {idx}. {call.call_url}")
    else:
        print("课后电话音频URL：无")

    try:
        model_output = call_gemini(prompt_text, calls, api_key)
    except Exception as exc:
        print(f"课后Gemini 调用失败：{exc}")
        return

    parsed_payload = extract_json_blob(model_output)
    formatted_output = (
        json.dumps(parsed_payload, ensure_ascii=False, indent=2)
        if parsed_payload
        else model_output
    )
    print_long_text("课后分析输出：", formatted_output)


def main() -> None:
    api_key = "sk-4u1m8BI2AaDYYmVc-p1vOg"
    if not api_key:
        raise EnvironmentError("Missing GEMINI_API_KEY")

    cases_by_teacher = fetch_leads()
    processed_cases = 0
    with mysql_connection() as conn:
        for teacher, case_list in cases_by_teacher.items():
            for case in case_list:
                window_start, window_end = compute_pre_window(case.attend_time, case.attend_period)
                calls = fetch_calls(case.uid, case.adviser_id, window_start, window_end)
                messages = fetch_wechat_messages(case.uid, case.adviser_id, window_start, window_end)
                prompt_text = build_pre_prompt(case, window_start, window_end, calls, messages)
                print("=" * 80)
                print(f"老师: {case.teacher_name} | UID: {case.uid} | 案例ID: {case.case_id}")
                print("Prompt内容：")
                print(prompt_text)

                if calls:
                    print("电话音频URL：")
                    for idx, call in enumerate(calls, 1):
                        print(f"  {idx}. {call.call_url}")
                else:
                    print("电话音频URL：无")

                try:
                    model_output = call_gemini(prompt_text, calls, api_key)
                except Exception as exc:
                    print(f"Gemini 调用失败：{exc}")
                    continue

                parsed_payload = extract_json_blob(model_output)
                if not parsed_payload:
                    print("Gemini 输出不是有效 JSON，跳过入库。")
                    continue

                row = build_analysis_row(case, parsed_payload)
                if not row:
                    print("Gemini 输出缺少 analysis 字段，跳过入库。")
                    continue

                try:
                    upsert_analysis_record(conn, row)
                    print("入库成功。")
                except Exception as db_exc:
                    print(f"写入数据库失败：{db_exc}")

                formatted_output = json.dumps(parsed_payload, ensure_ascii=False, indent=2)
                print_long_text("Gemini 输出：", formatted_output)

                run_post_class_analysis(case, api_key)

                processed_cases += 1
                if processed_cases >= TARGET_CASES_WITH_CALLS:
                    return

    print(f"仅找到 {processed_cases} 条符合条件的线索。")


if __name__ == "__main__":
    main()
