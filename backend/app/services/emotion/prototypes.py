from __future__ import annotations

from hashlib import sha256

from app.services.emotion.models import EmotionLabel

ALLOWED_SEMANTIC_LABELS: frozenset[EmotionLabel] = frozenset(
    {
        EmotionLabel.POSITIVE,
        EmotionLabel.CONFUSED,
        EmotionLabel.DISSATISFIED,
        EmotionLabel.ANXIOUS,
    }
)

PROTOTYPES: dict[EmotionLabel, tuple[tuple[str, str], ...]] = {
    EmotionLabel.DISSATISFIED: (
        ("p-diss-01", "排队排这么久，真是受够了"),
        ("p-diss-02", "等了半天还没轮到，太磨叽了"),
        ("p-diss-03", "讲解干巴巴的，一点意思都没有"),
        ("p-diss-04", "这导览也太敷衍了，啥也没讲清楚"),
        ("p-diss-05", "早知道就不来了，白跑一趟"),
        ("p-diss-06", "体验太差，花这个钱一点都不值"),
        ("p-diss-07", "门票这么贵，服务还这么烂"),
        ("p-diss-08", "人挤人，玩得一点都不开心"),
        ("p-diss-09", "卫生间又脏又臭，实在没法用"),
        ("p-diss-10", "东西又贵又难吃，太坑人了"),
    ),
    EmotionLabel.CONFUSED: (
        ("p-conf-01", "你刚才说的我没太听明白"),
        ("p-conf-02", "这条路到底该往哪边走"),
        ("p-conf-03", "能不能讲得简单点"),
        ("p-conf-04", "我没听懂，你再解释一下"),
        ("p-conf-05", "这指示牌上面写的啥意思"),
        ("p-conf-06", "你能说清楚一点吗"),
        ("p-conf-07", "你刚才的介绍我有点没听懂"),
        ("p-conf-08", "到底往左还是往右，我搞不清楚"),
        ("p-conf-09", "这两张地图画得不一样，我该信哪个"),
        ("p-conf-10", "这提示看得我一头雾水"),
    ),
    EmotionLabel.ANXIOUS: (
        ("p-anx-01", "时间不早了，我怕赶不上末班车"),
        ("p-anx-02", "我有点担心待会儿出不去了"),
        ("p-anx-03", "这里人太多了，我心里有点慌"),
        ("p-anx-04", "我怕一会儿找不到回去的路"),
        ("p-anx-05", "现在几点了，我有点着急"),
        ("p-anx-06", "手机快没电了，我担心联系不上人"),
        ("p-anx-07", "天色都暗了，我心里有点发慌"),
        ("p-anx-08", "要是迷路了可怎么办，我挺担心的"),
        ("p-anx-09", "发现手机不见了，心里七上八下"),
        ("p-anx-10", "再拖下去怕是来不及了"),
    ),
    EmotionLabel.POSITIVE: (
        ("p-pos-01", "这风景真是太震撼了"),
        ("p-pos-02", "你讲得真好，学到了不少东西"),
        ("p-pos-03", "这趟来得值，收获满满"),
        ("p-pos-04", "建筑太壮观了，特别美"),
        ("p-pos-05", "很满意这次的讲解，谢谢你"),
        ("p-pos-06", "太有意思了，我还想多听一会儿"),
        ("p-pos-07", "这里真漂亮，随便拍都好看"),
        ("p-pos-08", "体验很好，服务也很贴心"),
    ),
}

NEUTRAL_CONTRAST_PROTOTYPES: tuple[tuple[str, str], ...] = (
    ("n-fact-02", "几点关门"),
    ("n-fact-04", "卫生间在哪里"),
    ("n-fact-05", "这里离停车场远吗"),
    ("n-fact-06", "大佛有多高"),
    ("n-fact-07", "开放时间是从几点到几点"),
    ("n-fact-08", "有推荐的游览路线吗"),
    ("n-fact-09", "景区里能租轮椅吗"),
    ("n-fact-10", "里面有吃饭的地方吗"),
    ("n-fact-11", "今天有什么表演"),
    ("n-fact-12", "请问检票口在哪个方向"),
    ("n-fact-13", "小孩要买票吗"),
    ("n-fact-14", "从哪个门进去比较近"),
    ("n-fact-15", "洗手间在哪个方向"),
    ("n-fact-16", "有没有讲解器可以租"),
    ("n-fact-17", "停车场怎么走"),
    ("n-fact-18", "索道单程多少钱"),
    ("n-fact-19", "这里能寄存行李吗"),
    ("n-fact-20", "园区里有素食餐厅吗"),
    ("n-fact-21", "哪个位置拍照最好看"),
    ("n-fact-22", "有轮椅通道吗"),
    ("n-fact-23", "晚上几点有灯光表演"),
    ("n-fact-24", "婴儿车推得上去吗"),
    ("n-fact-25", "能不能带宠物进去"),
    ("n-fact-26", "怎么退票"),
)


def prototypes_fingerprint() -> str:
    payload = repr((PROTOTYPES, NEUTRAL_CONTRAST_PROTOTYPES)).encode("utf-8")
    return sha256(payload).hexdigest()[:12]
