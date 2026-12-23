import {FileImage,FileText,FileVideo,FileAudio,FileCode2,FileArchive,File} from 'lucide-vue-next'

// A single list keeps the finder, the scan settings and their summaries in sync.
export const kinds=[
  ['doc','文档',FileText,'pdf doc docx xls xlsx ppt pptx txt csv md rtf odt ods odp wps et epub'],
  ['image','图片',FileImage,'jpg jpeg png gif bmp webp tif tiff heic heif avif svg ico raw dng'],
  ['video','视频',FileVideo,'mp4 m4v mov mkv avi flv webm wmv mpg mpeg m2ts rmvb 3gp'],
  ['audio','音频',FileAudio,'mp3 wav flac m4a aac ogg opus wma aiff ape'],
  ['archive','压缩包',FileArchive,'zip rar 7z tar gz bz2 xz tgz zst cab'],
  ['code','代码',FileCode2,'c cpp h hpp cs java py js ts tsx jsx vue html css sql go rs php swift kt rb json xml yaml yml mjs sh ps1']
].map(([id,label,icon,types])=>({id,label,icon,types:types.split(' ')}))

export const imageSupported=name=>/\.(jpe?g|png|bmp|webp|tiff?|gif|heic|heif|avif)$/i.test(name)
const icons=new Map(kinds.flatMap(t=>t.types.map(ext=>[ext,t.icon])))
export const fileSymbol=name=>icons.get(name.slice(name.lastIndexOf('.')+1).toLowerCase())||File
export const splitTypes=txt=>txt.toLowerCase().split(/[，,;；、\s]+/).filter(Boolean).map(s=>s.replace(/^\*?\./,''))
export function extensionsOf(config){
  const groups=kinds.filter(k=>config.types.includes(k.id)).flatMap(k=>k.types)
  return [...new Set([...groups,...splitTypes(config.extensions)])].join(',')
}
export function typeSummary(config){
  const labels=kinds.filter(k=>config.types.includes(k.id)).map(k=>k.label)
  if(config.extensions.trim())labels.push('自定义')
  return labels.length>2?labels.length+' 类文件':labels.join('、')||'全部类型'
}

