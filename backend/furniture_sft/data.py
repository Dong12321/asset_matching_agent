"""Deterministic, synthetic Chinese requests. Held out texts never enter training."""
from collections import Counter
from .schema import Example, load_cases, project_cases

PAIRS = [("客厅","沙发","客沙"),("卧室","床","卧床"),("餐厅","餐桌","餐桌"),
         ("书房","书柜","书架"),("厨房","灯","厨灯"),("客厅","茶几","客几"),
         ("卧室","衣柜","卧衣"),("餐厅","餐椅","餐椅"),("书房","书桌","书写"),
         ("客厅","地毯","客毯"),("卧室","地毯","卧毯"),("客厅","灯具","客灯"),
         ("书房","椅子","书椅"),("主卧","床","卧床"),("餐厅","吊灯","餐灯"),
         ("次卧","衣柜","卧衣"),("主卧","灯","卧灯"),("书房","地毯","书毯")]
MATERIALS = {"沙": "皮布木","床":"布木皮","桌":"石木金","几":"石金木","椅":"金布皮",
             "架":"木金","写":"木金","衣":"金木","灯":"金","毯":"布"}
WORDS=dict(皮="皮质",布="布艺",木="木头",石="石材",金="金属")
SIMPLE={
"状":"户型图处理得如何了|上次的任务跑完没有|查一下现在的进度|渲染好了吗|帮忙看一下场景状态|图纸上传成功了吗|户型分析结束没有|建模已经完成了吗|提取户型信息有没有失败|效果图生成到哪了|进度怎么样|我的户型现在什么状态|怎么还没建完|效果图能看了吗|出图还剩多少时间|导入户型图顺利吗|场景搭建好没|查看建模进度|要等几分钟能生成完|看下有没出错|刚传的平面图解析好了吗|渲染任务完成多少了|处理状态发一下|场景建完了吧",
"房":"给我列出全部房间|哪几个房间能用|户型里面都有啥区域|展示户型的房间列表|我这套房有几间屋|室内一共有几个空间|有哪些房间|房间数量是多少|报一下各个房间名|我家是几室几厅|查一下识别出的房间|系统划分了哪些房间|房间清单给我看看|都包含哪些空间|户型一共分几间|各个区域叫什么名字|有几个房间可以做设计|这户型里有什么房间|房间列表|所有空间的名字|目前有多少房间|房间名字都列下|告诉我户型有哪些区域|当前有几个功能区",
"图":"之前图片里是哪里|我收到的图分别展示哪个房间|刚才那张图在哪拍的|照片对应的房间叫什么|这是哪个房间的渲染图|这幅效果图是哪间屋|第二个图画的是哪里|已有图片如何对应各个空间|上次渲出来的图是哪个房间|解释下这几张图片是哪儿|图三显示哪间房|第一张和第三张图都是什么房间|辨认下这张图片|这张图片是哪里|刚出的图对应哪个房间|哪张图是哪个区域|这几张渲染图都是哪里|上面那个图片具体是哪个空间|这些效果图分别画的哪间屋|帮我认下这是哪里的图|每张图片对应哪个空间|第一个图属于什么区域|这张图对应的是哪间|前面出的图是什么房间",
"聊":"大家好|你好呀|谢谢你的帮助|你叫什么|你会做什么|你能帮我做啥|今天的天气怎么样|你是谁呀|多谢多谢|明天见|好哒谢谢|先不需要了谢谢|再见啦|介绍一下你的功能|聊聊天吧|我能问你什么|给我讲个笑话|在吗|嗨|辛苦啦|你会设计吗|你是机器人吗|晚安|不错谢谢|你都能提供什么服务|早啊|好的知道了|以后再聊|你有什么功能|下午好呀",
"渲":"直接渲染|给我看看效果|帮我生成效果图|按当前状态出图|想看现在的布置效果|房子整体渲一张|先别换家具，直接渲染|什么都不用改，来个预览|现在就出张图吧|把方案渲出来",
"改":"想换一种风格|我想要原木风|家里有宠物帮我调整搭配|家里不够温馨|把整个空间改成法式|想让家里宽敞一点|看着有点挤了，帮我调整|整体换成奶油风|现在太暗了，改得明亮点|我喜欢北欧风，帮我搭配|太冷清了|风格统一一下|给我重新配一套家具|把整体弄得更简洁"
}


def training():
    data={}
    def add(text, code, history=""):
        if data.setdefault((history,text),code)!=code:
            raise ValueError(text)
    for label,samples in SIMPLE.items():
        for text in samples.split("|"):
            add(text,label+"无无无")
    for i,(room,item,pair) in enumerate(PAIRS):
        thing=room+"的"+item
        add("换一下"+thing,"改"+pair+"无")
        add(thing+"改成"+["现代简约风","侘寂风","原木风","奶油风"][i%4],"改"+pair+"无")
        add(thing+"太沉闷，想要轻盈些","改"+pair+"无")
        add(item+"帮我换个浅色的","改无"+pair[1]+"无")
        add(thing+"是什么材质的？","查"+pair+"无")
        add("查下"+thing+"的尺寸，别改","查"+pair+"无")
        add("看看"+room+item+"是哪个款式","查"+pair+"无")
        add(item+"现在是啥颜色","查无"+pair[1]+"无")
        focus="把"+thing+"改成原木风。"
        add("它用的什么材料？","查"+pair+"无",focus)
        add("再改小一点，颜色不要变","改"+pair+"无",focus)
        add(item+"也按上次的来。","改"+pair+"无",room+"走现代简约风。")
        add("看看现在这个房间的效果","渲"+pair[0]+"无无",focus)
        for j,k in enumerate(MATERIALS[pair[1]]):
            mat=WORDS[k]
            add(thing+"不要"+mat+"的","改"+pair+k)
            add("给我重选"+room+item+"，排除"+mat,"改"+pair+k)
            add(item+"不想用"+mat+"了","改无"+pair[1]+k)
            add("不要"+mat+"的，重新选。","改"+pair+k,focus)
            add("这件"+item+"是"+mat+"的吗","查无"+pair[1]+"无")
    for room,letter in [("客厅","客"),("主卧","卧"),("厨房","厨"),("书房","书"),("餐厅","餐"),("卧室","卧")]:
        for fmt in ["渲染{}","看看{}","给{}出张图","展示一下{}效果","不要改动，直接看{}的效果图","预览{}现在的样子"]:
            add(fmt.format(room),"渲"+letter+"无无")
        for fmt in ["{}有哪些家具","查一下{}的家具列表","{}现在都放了什么东西"]:
            add(fmt.format(room),"查"+letter+"无无")
        add(room+"整体调得更温暖一些","改"+letter+"无无")
    for place,objs,fields in [("客厅","沙发和茶几","客多"),("客厅","灯和地毯","客多"),
                            ("餐厅","餐桌餐椅","餐多"),("书房","书桌和书柜","书多"),
                            ("卧室","床和灯","卧多"),("客厅和餐厅","灯","多灯"),
                            ("主卧和客厅","地毯","多毯"),("客厅和书房","灯具","多灯")]:
        add("请调整"+place+"的"+objs,"改"+fields+"无")
        add(place+objs+"一起换成原木风","改"+fields+"无")
        add("再柔和点","改"+fields+"无","刚才换过"+place+"的"+objs)
    for pair in ("客厅和卧室","书房和餐厅","客厅和厨房","餐厅和主卧"):
        add("把"+pair+"都渲染出来","渲多无无")
    for text in ["餐厅桌椅和主卧衣柜统一一下","把书房书柜和客厅沙发改白","调整客厅灯和餐厅桌子的搭配"]:
        add(text,"改多多无")
    return [Example(text,label,hist) for (hist,text),label in data.items()]


def splits():
    train,val,test=training(),load_cases("validation"),load_cases("test")
    sets=[{e.prompt() for e in rows} for rows in (train,val,test)]
    sets.append({Example(t,"改无无无",h).prompt() for _,h,t in project_cases()})
    for i,part in enumerate(sets):
        for other in sets[:i]:
            if part & other:
                raise ValueError(f"Overlapping inputs {part & other}")
    return train,val,test


if __name__=="__main__":
    for rows in splits():
        print(len(rows),Counter(r.code[0] for r in rows))
