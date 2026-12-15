import streamlit as st
import sqlite3

# ===================== 配置项 =====================
AVG_MINUTES_PER_PERSON = 10  # 单人平均办理时长（分钟）
START_NUMBER = 1  # 每日起始号码
ADMIN_PASSWORD = "123456"  # 管理员密码
AUTO_REFRESH_SECONDS = 15  # 学生端自动刷新间隔（秒）
PASS_THRESHOLD = 3  # 过号分档阈值
DEFER_NEAR_OFFSET = 1  # 过号少：插入到当前叫号后第几位
DEFER_FAR_OFFSET = 3  # 过号多：插入到当前叫号后第几位
WINDOW_COUNT = 3  # 同时办理的窗口数量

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
DB_FILE = "queue_v2.db"


def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # 系统配置：存当前叫到的排序权重
    c.execute('''CREATE TABLE IF NOT EXISTS system_config
                 (key TEXT PRIMARY KEY, value REAL)''')
    c.execute("SELECT * FROM system_config WHERE key='current_weight'")
    if not c.fetchone():
        c.execute("INSERT INTO system_config VALUES ('current_weight', 0)")

    # 排队记录表
    # number: 原始号码；type: normal正常号 / deferred顺延号；sort_weight: 排序权重（决定叫号顺序）
    c.execute('''CREATE TABLE IF NOT EXISTS queue_records
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  number INTEGER,
                  type TEXT DEFAULT 'normal',
                  sort_weight REAL,
                  status TEXT DEFAULT 'waiting',
                  create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')

    conn.commit()
    conn.close()


def get_current_weight():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT value FROM system_config WHERE key='current_weight'")
    weight = c.fetchone()[0]
    conn.close()
    return weight


def set_current_weight(weight):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE system_config SET value=?", (weight,))
    conn.commit()
    conn.close()


def get_current_call():
    """获取当前叫到的号信息"""
    current_w = get_current_weight()
    if current_w == 0:
        return None  # 还没开始叫号

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT number, type, sort_weight FROM queue_records WHERE sort_weight = ?", (current_w,))
    res = c.fetchone()
    conn.close()
    if res:
        return {"number": res[0], "type": res[1], "weight": res[2]}
    return None


def get_waiting_queue():
    """获取所有等待中的队列，按排序权重升序"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT number, type, sort_weight FROM queue_records WHERE status='waiting' ORDER BY sort_weight ASC")
    rows = c.fetchall()
    conn.close()
    return [{"number": r[0], "type": r[1], "weight": r[2]} for r in rows]


def get_waiting_count_before(user_weight):
    """计算用户前面有多少人在等待（含顺延号）"""
    current_w = get_current_weight()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM queue_records WHERE status='waiting' AND sort_weight > ? AND sort_weight < ?",
              (current_w, user_weight))
    count = c.fetchone()[0]
    conn.close()
    return count


def take_new_number():
    """正常取号：排到队尾"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # 找当前最大号码
    c.execute("SELECT MAX(number) FROM queue_records WHERE type='normal'")
    max_num = c.fetchone()[0]
    next_num = max_num + 1 if max_num else START_NUMBER

    # 正常号排序权重 = 号码本身
    c.execute("INSERT INTO queue_records (number, type, sort_weight, status) VALUES (?, 'normal', ?, 'waiting')",
              (next_num, next_num))

    conn.commit()
    conn.close()
    return next_num, next_num  # 返回号码和权重


def batch_generate_test_numbers(count=10):
    """批量生成测试正常号"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT MAX(number) FROM queue_records WHERE type='normal'")
    max_num = c.fetchone()[0]
    start = max_num + 1 if max_num else START_NUMBER

    for i in range(count):
        num = start + i
        c.execute("INSERT INTO queue_records (number, type, sort_weight, status) VALUES (?, 'normal', ?, 'waiting')",
                  (num, num))

    conn.commit()
    conn.close()


def rejoin_queue(original_number, original_weight):
    """过号重新入队：按过号数量决定插入位置"""
    current_w = get_current_weight()
    passed_count = int(current_w - original_weight)  # 已过号的数量

    # 确定插入偏移量
    if passed_count <= PASS_THRESHOLD:
        offset = DEFER_NEAR_OFFSET
    else:
        offset = DEFER_FAR_OFFSET

    # 计算基准位置：当前叫号 + 偏移量 - 1 之后的小数位
    base_weight = int(current_w) + offset - 1

    # 找该基准位置已有的最大顺延权重，避免冲突
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT MAX(sort_weight) FROM queue_records WHERE sort_weight > ? AND sort_weight < ?",
              (base_weight, base_weight + 1))
    max_deferred = c.fetchone()[0]

    if max_deferred:
        new_weight = max_deferred + 0.1
    else:
        new_weight = base_weight + 0.1

    # 插入顺延号
    c.execute("INSERT INTO queue_records (number, type, sort_weight, status) VALUES (?, 'deferred', ?, 'waiting')",
              (original_number, new_weight))

    conn.commit()
    conn.close()

    # 计算插入后前方等待人数
    wait_count = get_waiting_count_before(new_weight)
    return new_weight, offset, wait_count


def delete_record(weight):
    """从队列中删除指定排序权重的记录（取消取号用）"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM queue_records WHERE sort_weight = ?", (weight,))
    conn.commit()
    conn.close()


def call_next():
    """叫下一号：按排序权重找下一个等待的号"""
    current_w = get_current_weight()
    queue = get_waiting_queue()

    if not queue:
        return False  # 没人了

    # 找权重大于当前的最小权重
    next_item = None
    for item in queue:
        if item["weight"] > current_w:
            next_item = item
            break

    if not next_item:
        return False

    set_current_weight(next_item["weight"])
    return next_item


def reset_queue():
    """重置所有数据"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM queue_records")
    c.execute("UPDATE system_config SET value=0 WHERE key='current_weight'")
    conn.commit()
    conn.close()


# ===================== 局部自动刷新：学生端排队状态 =====================
@st.fragment(run_every=AUTO_REFRESH_SECONDS)
def refresh_user_status():
    current_call = get_current_call()
    queue = get_waiting_queue()

    # 顶部状态卡
    col1, col2, col3 = st.columns(3)

    # 当前叫号
    if current_call:
        show_call = current_call["number"] if current_call["type"] == "normal" else "顺延号"
    else:
        show_call = "待开始"
    col1.metric("当前叫号", show_call)

    # 等待人数 + 预计时间：已取号显示个人数据，未取号显示总数据
    has_ticket = st.session_state.get("my_number") is not None
    if has_ticket:
        my_weight = st.session_state.my_weight
        personal_wait = get_waiting_count_before(my_weight)
        personal_time = round(personal_wait * AVG_MINUTES_PER_PERSON / WINDOW_COUNT)
        col2.metric("您前方等待", f"{personal_wait}人")
        col3.metric("您预计等待", f"{personal_time}分钟")
    else:
        total_wait = len(queue)
        total_time = round(total_wait * AVG_MINUTES_PER_PERSON / WINDOW_COUNT)
        col2.metric("队列总等待", f"{total_wait}人")
        col3.metric("预计总时长", f"{total_time}分钟")

    # 个人号码状态
    if has_ticket:
        my_num = st.session_state.my_number
        my_type = st.session_state.my_type
        my_weight = st.session_state.my_weight

        my_wait = get_waiting_count_before(my_weight)
        my_wait_time = round(my_wait * AVG_MINUTES_PER_PERSON / WINDOW_COUNT)

        show_num = f"{my_num} 号（顺延）" if my_type == 'deferred' else f"{my_num} 号"
        st.metric("我的号码", show_num)

        current_w = get_current_weight()
        is_calling = abs(my_weight - current_w) < 0.001  # 浮点比较
        is_passed = my_weight < current_w

        if is_calling:
            st.success("✅ 当前叫到您的号码，请前往窗口办理业务")
        elif is_passed:
            passed = int(current_w - my_weight)
            st.error(f"⚠️ 您已过号（已过{passed}个号）")

            # 正常号才能申请顺延，顺延号不能重复顺延
            if my_type == "normal":
                if st.button("重新入队（顺延）", type="primary", use_container_width=True):
                    new_weight, offset, wait_cnt = rejoin_queue(my_num, my_weight)
                    st.session_state.my_weight = new_weight
                    st.session_state.my_type = "deferred"
                    st.success(f"已插入到当前叫号后第{offset}位，前方还有{wait_cnt}人等待")
                    st.rerun()
            else:
                st.caption("顺延号不可再次申请顺延")
        else:
            st.info(f"前方还有 {my_wait} 人，预计等待 {my_wait_time} 分钟")
            if my_wait <= 3 and my_wait > 0:
                st.toast("即将叫到您的号码，请尽快前往大厅！", icon="⚠️")

        if st.button("取消取号", use_container_width=True):
            # 从数据库删除这条排队记录
            delete_record(my_weight)
            # 清空本地状态
            st.session_state.my_number = None
            st.session_state.my_type = None
            st.session_state.my_weight = None
            st.success("已取消取号，已从队列中移除")
            st.rerun()


# ===================== 主页面 =====================
def main():
    st.set_page_config(page_title="公费医疗排队助手", layout="centered")
    init_db()

    st.title("🏥 公费医疗排队助手")
    st.caption("北京工业大学一站式服务优化原型")

    tab_user, tab_admin = st.tabs(["学生端", "管理员端"])

    # ========== 学生端 ==========
    with tab_user:
        st.subheader("实时排队情况")
        refresh_user_status()

        st.divider()

        st.subheader("线上取号")
        if "my_number" not in st.session_state:
            st.session_state.my_number = None
            st.session_state.my_type = None
            st.session_state.my_weight = None

        if not st.session_state.my_number:
            if st.button("立即取号", type="primary", use_container_width=True):
                num, weight = take_new_number()
                st.session_state.my_number = num
                st.session_state.my_type = "normal"
                st.session_state.my_weight = weight
                st.success(f"取号成功！您的号码是 {num} 号")
                st.rerun()
            st.caption("取号后页面自动同步最新叫号状态，临近叫号将提醒您")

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
            current_call = get_current_call()
            if current_call:
                show_call = current_call["number"] if current_call["type"] == "normal" else "顺延号"
            else:
                show_call = "待开始"

            st.metric("当前叫到号", show_call)

            col_btn1, col_btn2 = st.columns(2)
            if col_btn1.button("叫下一号", type="primary", use_container_width=True):
                next_item = call_next()
                if next_item:
                    show = next_item["number"] if next_item["type"] == "normal" else "顺延号"
                    st.success(f"已叫号：{show}")
                else:
                    st.info("当前没有等待人员")
                st.rerun()

            if col_btn2.button("重置今日号码", use_container_width=True):
                reset_queue()
                st.session_state.my_number = None
                st.session_state.my_type = None
                st.session_state.my_weight = None
                st.success("已重置所有排队数据")
                st.rerun()

            st.divider()
            st.subheader("当前排队序列")
            queue = get_waiting_queue()
            if not queue:
                st.caption("暂无等待人员")
            else:
                for idx, item in enumerate(queue, 1):
                    label = f"{item['number']} 号（正常）" if item["type"] == "normal" else f"{item['number']} 号（顺延）"
                    st.write(f"{idx}. {label}")

            st.divider()
            st.caption("调试工具")
            if st.button("批量生成10个测试号", use_container_width=True):
                batch_generate_test_numbers(10)
                st.success("已生成10个测试正常号")
                st.rerun()

            st.caption(f"提示：学生端每{AUTO_REFRESH_SECONDS}秒自动同步最新状态")
        elif password:
            st.error("密码错误")


if __name__ == "__main__":
    main()

