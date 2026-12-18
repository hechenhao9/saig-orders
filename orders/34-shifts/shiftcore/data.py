"""Static definitions: robot stations, training modules and the fictional demo team (全部虚构)."""
from __future__ import annotations

OPEN_H, CLOSE_H = 8, 20          # 门店营业 08:00–20:00，按整点时段排班
MIN_SHIFT_H = 2                  # 每个班次最短 2 小时
MIN_OVERNIGHT_REST_H = 11        # 跨天休息至少 11 小时
DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

STATIONS = [
    {"id": "coffee", "name": "咖啡制作", "robots": 2, "module": "m_coffee"},
    {"id": "order", "name": "点单接待", "robots": 2, "module": "m_order"},
    {"id": "deliver", "name": "送餐巡场", "robots": 3, "module": "m_deliver"},
]
STATION_NAME = {s["id"]: s["name"] for s in STATIONS}

# 便利/支持选项：全部由伙伴本人自愿选择，只用于调整排班和界面，不记录任何医疗信息
ACCOMMODATIONS = {
    "voice": "偏好语音操作",
    "large": "偏好大字界面",
    "contrast": "偏好高对比界面",
    "long_rest": "需要较长休息（两段班之间至少 2 小时）",
    "short_block": "每段连续上岗不超过 2 小时",
    "screen_reader": "使用读屏软件",
}

SAFETY = "m_safety"
MODULES = [
    {
        "id": SAFETY, "title": "机器人远程操控安全", "minutes": 15, "station": None, "required": True,
        "sections": [
            ("开始前检查", "登录操控台后，先确认画面右上角显示“连接正常”和延迟数字。延迟超过 300 毫秒时，请先暂停操控并告诉值班店长。"),
            ("安全区域", "机器人周围 50 厘米是安全区域。顾客或同事进入安全区域时，机器人会自动减速；请不要手动加速。"),
            ("紧急停止", "任何时候按键盘 Esc 键或说“停止”，机器人会立即停下。停下后由值班店长到场确认，再继续工作。"),
            ("求助", "遇到看不清、听不清或不确定的情况，直接按“呼叫店长”。求助是正常流程，不会影响评价。"),
        ],
        "quiz": [
            {"q": "延迟超过 300 毫秒时应该怎么做？", "options": ["继续操控", "先暂停并告诉值班店长", "退出登录不说明"], "answer": 1},
            {"q": "让机器人立即停下的方式是？", "options": ["按 Esc 键或说“停止”", "关闭浏览器", "等待机器人自己停下"], "answer": 0},
            {"q": "不确定怎么处理时，下面哪种做法正确？", "options": ["自己猜着处理", "按“呼叫店长”求助", "跳过这一单"], "answer": 1},
        ],
    },
    {
        "id": "m_coffee", "title": "咖啡制作流程", "minutes": 20, "station": "coffee", "required": False,
        "sections": [
            ("接单", "新订单会显示在屏幕左侧并有提示音。读屏用户可以按 J 键跳到下一张订单。"),
            ("制作", "按订单选择配方按钮，机器人会自动研磨、萃取和打奶。每一步完成后，屏幕会朗读“下一步”。"),
            ("出杯", "出杯前确认杯贴上的取餐号与订单一致，再点击“出杯”。"),
            ("清洁", "每制作 20 杯，系统提醒执行一次清洁程序，约 2 分钟。"),
        ],
        "quiz": [
            {"q": "出杯前要核对什么？", "options": ["杯贴取餐号与订单一致", "顾客的手机号", "机器人电量"], "answer": 0},
            {"q": "多久执行一次清洁程序？", "options": ["每 5 杯", "每 20 杯", "每天一次"], "answer": 1},
            {"q": "读屏用户跳到下一张订单的按键是？", "options": ["J 键", "Q 键", "回车键"], "answer": 0},
        ],
    },
    {
        "id": "m_order", "title": "点单接待与服务礼仪", "minutes": 20, "station": "order", "required": False,
        "sections": [
            ("问候", "顾客走近点单机器人时，用“您好，欢迎光临，请问想喝点什么？”开始。语速放慢，一次只问一件事。"),
            ("确认", "复述一遍订单：品名、杯型、温度、数量。顾客确认后再提交。"),
            ("尊重", "每位顾客、每位伙伴都值得同样的尊重。不评论他人的外貌、口音或身体状况。"),
            ("交接", "需要店内同事协助时，点击“请同事协助”，系统会通知在店同事。"),
        ],
        "quiz": [
            {"q": "提交订单前应该？", "options": ["复述品名、杯型、温度、数量并等顾客确认", "直接提交", "让顾客自己再点一次"], "answer": 0},
            {"q": "问顾客问题时，下面哪个更好？", "options": ["一次问很多问题", "一次只问一件事", "不问直接猜"], "answer": 1},
            {"q": "需要店内同事帮忙时怎么做？", "options": ["点击“请同事协助”", "离开操控台", "让顾客去找人"], "answer": 0},
        ],
    },
    {
        "id": "m_deliver", "title": "送餐巡场与避障", "minutes": 20, "station": "deliver", "required": False,
        "sections": [
            ("取餐", "出餐口亮灯后，把送餐机器人开到出餐口，等托盘感应到餐品后系统会朗读桌号。"),
            ("路线", "系统会推荐路线。遇到通道被占用时，机器人会停下并提示，可选择“等待”或“绕行”。"),
            ("送达", "到桌后说“您好，这是您的餐点”，等待顾客取走后点击“送达”。"),
            ("巡场", "空闲时按巡场路线慢速巡视，留意需要回收的餐具。"),
        ],
        "quiz": [
            {"q": "通道被占用时可以选择？", "options": ["加速冲过去", "等待或绕行", "原地掉头回去"], "answer": 1},
            {"q": "什么时候点击“送达”？", "options": ["到桌后立即", "顾客取走餐点后", "出发时"], "answer": 1},
            {"q": "空闲时应该？", "options": ["按巡场路线慢速巡视", "关闭机器人", "停在门口"], "answer": 0},
        ],
    },
]
MODULE_BY_ID = {m["id"]: m for m in MODULES}


def A(*spans):
    """Availability helper: A((8, 12), (14, 18)) -> [[8, 12], [14, 18]]."""
    return [list(s) for s in spans]


# 20 位虚构伙伴（姓名、时段、时薪均为演示虚构）。avail: 周一..周日 每天可工作的时段 [开始, 结束)
EMPLOYEES = [
    # name, wage(分/时), max_week, max_day, avail(7 days), trained stations, prefer stations, accommodations
    ("林晓禾", 2800, 30, 6, [A((8, 14))] * 5 + [A((9, 13)), []], ["coffee", "order"], ["coffee"], ["voice"]),
    ("周以安", 2700, 24, 5, [A((8, 12))] * 6 + [[]], ["order", "deliver", "coffee"], ["order"], []),
    ("陈语桐", 2600, 20, 4, [A((12, 18))] * 5 + [[], []], ["coffee", "deliver"], ["deliver"], ["large", "contrast"]),
    ("许望舒", 2900, 28, 6, [A((14, 20))] * 5 + [A((12, 20)), []], ["coffee", "order", "deliver"], ["coffee"], ["screen_reader", "voice"]),
    ("赵知夏", 2600, 16, 4, [[], [], [], [], [], A((8, 16)), A((8, 16))], ["order", "deliver", "coffee"], ["deliver"], []),
    ("孙北辰", 2700, 24, 6, [A((8, 12), (15, 20))] * 5 + [A((15, 20)), []], ["deliver"], ["deliver"], ["long_rest"]),
    ("吴清越", 2800, 20, 4, [A((10, 16))] * 4 + [[], A((10, 16)), A((10, 16))], ["coffee"], ["coffee"], ["short_block"]),
    ("郑可岚", 2600, 12, 4, [[], A((16, 20)), [], A((16, 20)), [], A((14, 20)), A((14, 20))], ["order"], ["order"], ["voice", "large"]),
    ("王一苇", 2700, 25, 5, [A((8, 15))] * 5 + [A((8, 15)), []], ["order", "coffee"], ["order"], []),
    ("冯星野", 2600, 24, 6, [[], [], [], A((15, 20)), A((15, 20)), A((10, 20)), A((10, 20))], ["deliver", "coffee", "order"], ["deliver"], []),
    ("何若溪", 3000, 30, 6, [A((8, 14))] * 3 + [A((14, 20))] * 2 + [A((8, 14)), []], ["coffee", "order", "deliver"], [], ["screen_reader"]),
    ("高思远", 2600, 15, 3, [A((17, 20))] * 5 + [[], A((16, 20))], ["deliver"], ["deliver"], ["short_block"]),
    ("罗听澜", 2700, 22, 5, [A((12, 17))] * 5 + [[], A((12, 17))], ["order", "coffee"], ["coffee"], ["contrast"]),
    ("梁初晴", 2600, 20, 6, [[], [], [], [], A((14, 20)), A((8, 20)), A((8, 20))], ["coffee", "order", "deliver"], ["order"], ["voice"]),
    ("宋明澈", 2800, 20, 4, [A((16, 20))] * 5 + [A((16, 20)), A((16, 20))], ["coffee", "order", "deliver"], ["order"], []),
    ("唐亦舟", 2600, 22, 4, [A((8, 12))] * 5 + [[], A((8, 18))], ["coffee", "deliver", "order"], ["coffee"], ["large"]),
    ("韩小满", 2600, 16, 4, [A((11, 15))] * 5 + [[], A((11, 15))], ["deliver", "coffee"], ["deliver"], ["long_rest", "voice"]),
    ("曹云起", 2700, 22, 5, [A((12, 17))] * 5 + [A((12, 18)), A((12, 18))], ["order", "deliver"], ["order"], []),
    ("邓春和", 2600, 12, 4, [[], [], A((16, 20)), [], [], A((16, 20)), A((16, 20))], ["coffee", "order"], ["coffee"], ["screen_reader", "large"]),
    ("谢沐阳", 2800, 24, 6, [A((14, 20)), A((14, 20)), [], A((14, 20)), A((14, 20)), A((8, 14)), A((8, 14))], ["deliver", "order", "coffee"], [], ["contrast"]),
]
# 演示时“陈语桐”尚未完成「送餐巡场」培训（她会在员工端现场完成，用来演示培训解锁岗位）
PENDING_TRAINING = {"陈语桐": ["deliver"], "曹云起": ["deliver"]}


def default_demand():
    """need[day][station][hour] -> 人数。早 / 午 / 晚三个高峰，周末送餐更忙。"""
    need = {}
    for d in range(7):
        need[d] = {}
        for st in ("coffee", "order", "deliver"):
            row = {}
            for h in range(OPEN_H, CLOSE_H):
                n = 1
                if st == "coffee" and (8 <= h < 10 or 12 <= h < 14 or 17 <= h < 19):
                    n = 2
                if st == "order" and (8 <= h < 9 or 12 <= h < 13):
                    n = 2
                if st == "deliver" and (11 <= h < 14 or 17 <= h < 20):
                    n = 2
                if st == "deliver" and d >= 5 and 12 <= h < 14:
                    n = 3
                row[h] = n
            need[d][st] = row
    # 周三晚高峰送餐加派 1 人（店长设的需求高于可用人手，用来演示“缺口原因”）
    for h in (18, 19):
        need[2]["deliver"][h] = 3
    return need
