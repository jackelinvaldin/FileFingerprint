<script setup>
import {ChevronDown} from 'lucide-vue-next'
import {useWorkspace} from '../lib/model'
const ws=useWorkspace()
const topics=[
  ['从哪里开始？','在“新建扫描”里选“常规扫描”查找重复文件，或选“AI 图片扫描”查找相似图片。选择一个或多个文件夹后即可开始。扫描时可以离开软件，进度会显示在通知栏。'],
  ['拱形标识代表什么？','每个标识由文件的 SHA-256 计算画出，线条的长短和断点各不相同。内容完全相同的文件，标识也完全相同。它方便辨认，判断重复仍以 SHA-256 和逐字节核验为准。'],
  ['怎样快速查找文件？','打开“快速查找”，选全部文件或指定文件夹，按名称、路径或类型筛选。点缩略图看大图，点文件名可以打开、分享、定位或复制路径。结果只在本次运行期间保留。也可以点右上角的“命令面板”，输入文件名直接查找。'],
  ['怎样分析存储空间？','打开“存储分析”，选整台设备、某个存储位置或文件夹。点环形图或右侧列表逐层进入文件夹，点路径返回上层。“类型”按文件种类统计，“大文件”按占用从大到小列出，可以勾选后移到回收站。分析只读取文件名、大小和时间，不读取内容。系统和应用占用的空间由安卓管理，可以在系统的存储设置中查看。'],
  ['怎样换色、换深色或关闭声音？','点击右上角的“个性化”，可以选择主题颜色、浅色或深色外观，调整字号、点击烟花、动画、振动和音效。'],
  ['怎么判断重复？','先按大小筛选，再计算 SHA-256，最后逐字节核验。相似图片根据 pHash 和汉明距离筛选，只供人工标记。'],
  ['怎样使用 AI 图片扫描？','选择“AI 图片扫描”，添加文件夹，点“开始 AI 扫描”。本机使用 MobileNetV2 提取图片特征，再用训练好的同源判别模型匹配。匹配分只用于排序。即使两张图完全相同，AI 也不会清理文件。'],
  ['怎样让 AI 学习？','识别完成后，可以看推荐结果或点“自选两张”。保持“AI 学习”开启，点“确认相似”或“不同”即可调整推荐。点“撤销”可收回标记。关闭开关可暂停学习并使用基础分。重置会清除所有学习样本，保留人工标记。'],
  ['怎么查看和对比图片？','点击任意缩略图查看大图，双指缩放，左右滑动切换，向下拖动关闭。对比两张图片时，点右下角的“滑动对比”，拖动分界线查看差别。'],
  ['如何清理和还原？','在重复组中勾选要移走的文件，点击“移到回收站”并确认。每组最后一份无法勾选。“自动勾选”可以按修改时间或路径长短处理本页各组。刚移走的文件可以在提示条上直接撤销，之后也能在“回收站”里还原。遇到重名可输入新文件名。'],
  ['怎样释放空间？','软件有独立的回收站。文件仍在手机上，只有彻底删除后才会释放空间。删除前会核验另一份副本，无法确认时会跳过。从“存储分析”移入的文件没有副本可以核对，删除后无法找回，请先确认不再需要。'],
  ['回收站文件存在哪里？','文件保存在扫描或分析目录下的隐藏文件夹 .filefingerprint-bin 中。分析整个存储时，保存在文件所在的顶层文件夹下。相册和其他应用看不到其中的内容。清除软件数据或卸载软件前，请先还原所需文件，否则只能用文件管理器手动找回。'],
  ['如何清空记录？','在历史记录中点击“清空记录”并确认。清空记录不会影响回收站。'],
  ['为什么需要文件访问权限？','查找重复文件、移到回收站和存储分析都要读写手机上的文件，所以需要“所有文件访问权限”。软件没有申请联网权限，文件和图片不会离开手机。'],
  ['遇到异常怎么办？','软件会跳过链接，以及安卓不允许读取的目录，例如 Android/data。文件发生变化时，请关闭相关应用后重新扫描。遇到需核查的记录，请在历史记录中检查原路径和目标位置。']
]
const moves=[['左右滑动','切换大图，或上一对、下一对图片'],['双指张合','缩放图片'],['向下拖动','关闭大图和弹出的面板'],['长按','查看被截断的名称和路径'],['返回手势','关闭面板，回到上级文件夹或上一个页面']]
</script>
<template>
  <div class="topics">
    <details v-for="([q,a],i) in topics" :key="q" name="help" :open="i===0"><summary>{{q}}<ChevronDown/></summary><p>{{a}}</p></details>
  </div>
  <section><h3>手势操作</h3><dl><div v-for="[k,t] in moves" :key="k"><dt>{{k}}</dt><dd>{{t}}</dd></div></dl></section>
  <section><h3>文件指纹 {{ws.session.version}}</h3><p>本地重复文件检测与清理工具，安卓版</p><small class="wrap">记录保存在 {{ws.session.data_dir}}</small></section>
</template>
<style scoped>
.topics{display:grid;gap:.2rem;margin-inline:-.8rem}
details{border-radius:var(--r);padding:0 .8rem;transition:background .25s;interpolate-size:allow-keywords}
details[open]{background:var(--well)}
details::details-content{height:0;overflow:hidden;opacity:0;transition:height .4s var(--ease),opacity .25s,content-visibility .4s allow-discrete}
details[open]::details-content{height:auto;opacity:1}
summary{width:100%;display:flex;justify-content:space-between;align-items:center;list-style:none;color:var(--ink);padding:.6rem 0;margin:0!important}
summary svg{color:var(--dim);transition:transform .4s var(--ease)}
details[open] summary{font-weight:600}
details[open] summary svg{transform:rotate(180deg)}
details p{padding-bottom:.9rem}
dl{display:grid;gap:.55rem;margin-top:.6rem}
dl div{display:grid;grid-template-columns:5.4rem 1fr;gap:.8rem}
dt{font-weight:600}dd{color:var(--dim)}
</style>
