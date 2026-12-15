import streamlit as st
import sqlite3
from datetime import datetime

# ===================== 配置项 =====================
AVG_MINUTES_PER_PERSON = 10  # 单人平均办理时长（分钟）
START_NUMBER = 1  # 每日起始叫号
ADMIN_PASSWORD = "123456"  # 管理员密码
AUTO_REFRESH_SECONDS = 5  # 学生端自动刷新间隔（秒）

# 错峰预测数据
FORECAST_DATA = [
    {"scene": "开学季", "weekday": "周三", "time_slot": "13:30-17:00", "wait_people": 30, "wait_minutes": 120,
     "level": "拥挤"},
    {"scene": "开学季", "weekday": "周一/周二/周四/周五", "time_slot": "13:30-17:00", "wait_people": 15,
     "wait_minutes": 60, "level": "一般"},
    {"scene": "普通周", "weekday": "所有工作日", "time_slot": "13:30-17:00", "wait_people": 5, "wait_minutes": 20,
     "level": "畅通"},
]


# ===================== 数据库操作 =====================
def init_db():
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS system_config
                 (key TEXT PRIMARY KEY, value INTEGER)''')
    c.execute("SELECT * FROM system_config WHERE key='current_number'")
    if not c.fetchone():
        c.execute("INSERT INTO system_config VALUES ('current_number', ?)", (START_NUMBER,))

    c.execute('''CREATE TABLE IF NOT EXISTS queue_records
                 (number INTEGER PRIMARY KEY,
                  status TEXT DEFAULT 'waiting',
                  type TEXT DEFAULT 'normal',
                  create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')

    conn.commit()
    conn.close()


def get_current_number():
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    c.execute("SELECT value FROM system_config WHERE key='current_number'")
    num = c.fetchone()[0]
    conn.close()
    return num


def set_current_number(new_num):
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    c.execute("UPDATE system_config SET value=?", (new_num,))
    conn.commit()
    conn.close()


def get_waiting_count():
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    current = get_current_number()
    c.execute("SELECT COUNT(*) FROM queue_records WHERE status='waiting' AND number > ?", (current,))
    count = c.fetchone()[0]
    conn.close()
    return count


def take_new_number():
    """正常取号：排到队尾"""
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    c.execute("SELECT MAX(number) FROM queue_records")
    max_num = c.fetchone()[0]
    next_num = max_num + 1 if max_num else START_NUMBER

    c.execute("INSERT INTO queue_records (number, status, type) VALUES (?, 'waiting', 'normal')", (next_num,))
    conn.commit()
    conn.close()
    return next_num, 'normal'


def batch_generate_test_numbers(count=10):
    """批量生成测试号"""
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    c.execute("SELECT MAX(number) FROM queue_records")
    max_num = c.fetchone()[0]
    start = max_num + 1 if max_num else START_NUMBER

    for i in range(count):
        num = start + i
        c.execute("INSERT INTO queue_records (number, status, type) VALUES (?, 'waiting', 'normal')", (num,))

    conn.commit()
    conn.close()


def rejoin_queue():
    """过号重新入队：顺延到当前叫号的下一位，标注顺延号"""
    current_num = get_current_number()
    target_num = current_num + 1

    conn = sqlite3.connect('queue.db')
    c = conn.cursor()

    while True:
        c.execute("SELECT number FROM queue_records WHERE number = ?", (target_num,))
        if not c.fetchone():
            break
        target_num += 1

    c.execute("INSERT INTO queue_records (number, status, type) VALUES (?, 'waiting', 'deferred')", (target_num,))
    conn.commit()
    conn.close()
    return target_num


def call_next():
    current = get_current_number()
    set_current_number(current + 1)


def reset_queue():
    conn = sqlite3.connect('queue.db')
    c = conn.cursor()
    c.execute("DELETE FROM queue_records")
    c.execute("UPDATE system_config SET value=?", (START_NUMBER,))
    conn.commit()
    conn.close()


# ===================== 页面交互 =====================
def main():
    st.set_page_config(page_title="公费医疗排队助手", layout="centered")
    init_db()

    st.title("🏥 公费医疗排队助手")
    st.caption("北京工业大学一站式服务优化原型")

    tab_user, tab_admin = st.tabs(["学生端", "管理员端"])

    # ========== 学生端 ==========
    with tab_user:
        # 自动刷新：每5秒自动刷新页面，同步最新叫号状态
        st.markdown(
            f"""
            <meta http-equiv="refresh" content="{AUTO_REFRESH_SECONDS}">
            """,
            unsafe_allow_html=True
        )

        current_num = get_current_number()
        wait_count = get_waiting_count()
        wait_time = wait_count * AVG_MINUTES_PER_PERSON

        st.subheader("实时排队情况")
        col1, col2, col3 = st.columns(3)
        col1.metric("当前叫号", current_num)
        col2.metric("前方等待", f"{wait_count}人")
        col3.metric("预计等待", f"{wait_time}分钟")

        st.divider()

        st.subheader("线上取号")
        if "my_number" not in st.session_state:
            st.session_state.my_number = None
            st.session_state.my_type = None

        if not st.session_state.my_number:
            if st.button("立即取号", type="primary", use_container_width=True):
                my_num, my_type = take_new_number()
                st.session_state.my_number = my_num
                st.session_state.my_type = my_type
                st.success(f"取号成功！您的号码是 {my_num} 号")
                st.rerun()
            st.caption("取号后可随时查看进度，临近叫号将提醒您")
        else:
            my_num = st.session_state.my_number
            my_type = st.session_state.my_type
            my_wait = max(0, my_num - current_num)
            my_wait_time = my_wait * AVG_MINUTES_PER_PERSON
            is_passed = my_num <= current_num
            is_calling = my_num == current_num

            show_num = f"{my_num} 号（顺延）" if my_type == 'deferred' else f"{my_num} 号"
            st.metric("我的号码", show_num)

            # 叫到号了：显示办理提示
            if is_calling:
                st.success("✅ 当前叫到您的号码，请前往窗口办理业务")
            # 过号了
            elif is_passed:
                st.error("⚠️ 您已过号，重新入队将顺延至当前叫号的下一位")
                if st.button("重新入队", type="primary", use_container_width=True):
                    new_num = rejoin_queue()
                    st.session_state.my_number = new_num
                    st.session_state.my_type = 'deferred'
                    st.success(f"已重新入队，新号码：{new_num} 号（顺延），下一位即可叫到")
                    st.rerun()
            # 等待中
            else:
                st.info(f"前方还有 {my_wait} 人，预计等待 {my_wait_time} 分钟")
                if my_wait <= 3 and my_wait > 0:
                    st.toast("即将叫到您的号码，请尽快前往大厅！", icon="⚠️")

            if st.button("取消取号", use_container_width=True):
                st.session_state.my_number = None
                st.session_state.my_type = None
                st.rerun()

        st.divider()

        st.subheader("错峰办理建议")
        scene = st.radio(
            "选择当前时段",
            ["普通周", "开学季"],
            horizontal=True,
            format_func=lambda x: "开学季（前2周）" if x == "开学季" else x
        )

        filtered = [x for x in FORECAST_DATA if x["scene"] == scene]
        for item in filtered:
            level_color = {"拥挤": "🔴", "一般": "🟡", "畅通": "🟢"}[item["level"]]
            with st.container(border=True):
                col_a, col_b, col_c = st.columns([2, 1, 1])
                col_a.write(f"**{item['weekday']}**")
                col_a.caption(item["time_slot"])
                col_b.write(f"{level_color} {item['level']}")
                col_c.write(f"约等 {item['wait_minutes']} 分钟")

        st.caption("💡 建议优先选择「畅通」时段办理，节省等待时间")

    # ========== 管理员端 ==========
    with tab_admin:
        st.subheader("管理员控制台")
        password = st.text_input("管理员密码", type="password")

        if password == ADMIN_PASSWORD:
            current_num = get_current_number()
            st.metric("当前叫到号", current_num)

            col_btn1, col_btn2 = st.columns(2)
            if col_btn1.button("叫下一号", type="primary", use_container_width=True):
                call_next()
                st.success(f"已叫号：{current_num + 1}")
                st.rerun()

            if col_btn2.button("重置今日号码", use_container_width=True):
                reset_queue()
                st.session_state.my_number = None
                st.session_state.my_type = None
                st.success("号码已重置为1")
                st.rerun()

            st.divider()
            st.caption("调试工具")
            if st.button("批量生成10个测试号", use_container_width=True):
                batch_generate_test_numbers(10)
                st.success("已生成10个测试排队号")
                st.rerun()

            st.caption("提示：叫号后学生端页面将在5秒内自动同步更新")
        elif password:
            st.error("密码错误")


if __name__ == "__main__":
    main()

