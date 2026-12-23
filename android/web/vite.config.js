import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'

// A finger leaves no pointer behind. Rules for hovering only apply where a mouse is connected,
// otherwise the last button touched would stay lit.
const hover={
  postcssPlugin:'hover-with-a-mouse',
  OnceExit(root,{AtRule}){
    root.walkRules(rule=>{
      if(!rule.selector.includes(':hover')||rule.parent.type==='atrule'&&/keyframes|media/.test(rule.parent.name)&&rule.parent.params.includes('hover'))return
      const with_=rule.selectors.filter(s=>s.includes(':hover')),rest=rule.selectors.filter(s=>!s.includes(':hover'))
      const media=new AtRule({name:'media',params:'(hover:hover)'})
      media.append(rule.clone({selectors:with_}))
      rule.after(media)
      if(rest.length)rule.selectors=rest
      else rule.remove()
    })
  }
}
export default defineConfig({plugins:[vue()],css:{postcss:{plugins:[hover]}},build:{sourcemap:false,target:'chrome111',modulePreload:false}})
