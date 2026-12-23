<script setup>
import {ChevronDown} from 'lucide-vue-next'
import {useWorkspace} from '../lib/model'
const ws=useWorkspace()
const topics=[
  ['从哪里开始？','在“新建扫描”里选“常规扫描”查找重复文件，或选“AI 图片扫描”查找相似图片。选择一个或多个文件夹后即可开始，也可以把文件夹直接拖进窗口。'],
  ['拱形标识代表什么？','每个标识由文件的 SHA-256 计算画出，线条的长短和断点各不相同。内容完全相同的文件，标识也完全相同。它方便辨认，判断重复仍以 SHA-256 和逐字节核验为准。'],
  ['怎样快速查找文件？','打开“快速查找”，选全机或指定文件夹，按名称、路径或类型筛选。点击缩略图看大图，点“定位”在文件夹中选中文件。结果只在本次运行期间保留。也可以按 Ctrl + K，输入文件名直接查找。'],
  ['怎样分析存储空间？','打开“存储分析”，选整台设备、某个磁盘或文件夹。点环形图或右侧列表逐层进入文件夹，点路径返回上层。“类型”按文件种类统计，“大文件”按占用从大到小列出，可以勾选后移到回收站。分析只读取文件名、大小和时间，不读取内容。系统和程序文件只能查看。'],
  ['怎样换色、换深色或关闭声音？','点击底部的“个性化”，可以选择主题颜色、浅色或深色外观，调整字号、点击烟花、动画和音效。'],
  ['怎么判断重复？','先按大小筛选，再计算 SHA-256，最后逐字节核验。相似图片根据 pHash 和汉明距离筛选，只供人工标记。'],
  ['怎样使用 AI 图片扫描？','选择“AI 图片扫描”，添加文件夹，点“开始 AI 扫描”。本机使用 MobileNetV2 提取图片特征，再用训练好的同源判别模型匹配。匹配分只用于排序。即使两张图完全相同，AI 也不会清理文件。'],
  ['怎样让 AI 学习？','识别完成后，可以看推荐结果或点“自选两张”。保持“AI 学习”开启，点“确认相似”或“不同”即可调整推荐。点“撤销”可收回标记。关闭开关可暂停学习并使用基础分。重置会清除所有学习样本，保留人工标记。'],
  ['怎么查看和对比图片？','点击任意缩略图查看大图，滚轮缩放，左右方向键切换，Esc 关闭。对比两张图片时，点右下角的“滑动对比”，拖动分界线查看差别。'],
  ['如何清理和还原？','在重复组中勾选要移走的文件，点击“移到回收站”并确认。每组最后一份无法勾选。“自动勾选”可以按修改时间或路径长短处理本页各组。刚移走的文件可以在提示条上直接撤销，之后也能在“回收站”里还原。遇到重名可输入新文件名。'],
  ['怎样释放空间？','软件有独立的回收站。文件仍在原磁盘上，只有彻底删除后才会释放空间。删除前会核验另一份副本，无法确认时会跳过。从“存储分析”移入的文件没有副本可以核对，删除后无法找回，请先确认不再需要。'],
  ['回收站文件存在哪里？','文件保存在扫描或分析目录下的隐藏文件夹 .filefingerprint-bin 中。分析整个磁盘时，保存在用户文件夹或文件所在的顶层文件夹下。请勿手动删除此文件夹或软件数据。移动或删除扫描目录前，请先还原所需文件。'],
  ['如何清空记录？','在历史记录中点击“清空记录”并确认。清空记录不会影响回收站。'],
  ['遇到异常怎么办？','系统会跳过链接和受保护的目录。文件被占用或发生变化时，请关闭相关程序后重新扫描。遇到需核查的记录，请在历史记录中检查原路径和目标位置。']
]
const keys=[[['Ctrl','K'],'命令面板，也能查找文件'],[['Ctrl','1–6'],'切换页面'],[['↑','↓'],'切换重复组'],[['X'],'勾选或取消本组副本'],[['←','→'],'上一对、下一对图片'],[['S'],'标记为相似'],[['D'],'标记为不同'],[['U'],'撤销标记']]
</script>
<template>
  <div class="topics">
    <details v-for="([q,a],i) in topics" :key="q" name="help" :open="i===0"><summary>{{q}}<ChevronDown/></summary><p>{{a}}</p></details>
  </div>
  <section><h3>键盘操作</h3><div class="keys"><p v-for="[k,t] in keys" :key="t"><span><kbd v-for="x in k" :key="x">{{x}}</kbd></span>{{t}}</p></div></section>
  <section><h3>文件指纹 {{ws.session.version}}</h3><p>本地重复文件检测与清理工具</p><small class="wrap">记录保存在 {{ws.session.data_dir}}</small></section>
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
.keys{display:grid;gap:.45rem;margin-top:.6rem}
.keys p{display:flex;align-items:center;gap:1rem}
.keys span{display:flex;gap:.3rem;width:6rem}
</style>
