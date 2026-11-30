// 海报墙疏密：舒展（默认，7 列）/ 紧凑（多两三列，一屏看更多）。按浏览器记住。
import { ref, type Ref } from 'vue'

export type WallDensity = 'comfy' | 'compact'

const KEY = 'snh_crawler_wall_density'

function read(): WallDensity {
  try {
    return localStorage.getItem(KEY) === 'compact' ? 'compact' : 'comfy'
  } catch {
    return 'comfy'
  }
}

export function useWallDensity(): { density: Ref<WallDensity>; setDensity: (v: WallDensity) => void } {
  const density = ref<WallDensity>(read())
  function setDensity(v: WallDensity): void {
    density.value = v
    try {
      localStorage.setItem(KEY, v)
    } catch {
      // 隐私模式写不进去时只在本次会话生效
    }
  }
  return { density, setDensity }
}
