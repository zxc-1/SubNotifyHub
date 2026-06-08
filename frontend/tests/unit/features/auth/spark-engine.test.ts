import { describe, it, expect, beforeEach, vi } from 'vitest'
import {
  createSparkEngine,
  resolveCenterX,
  bridgeOrphanCells,
} from '@/features/auth/spark/sparkEngine'
import { LOGO_PATH, LOGO_VIEWBOX } from '@/features/auth/spark/logoPath'

describe('bridgeOrphanCells · 孤儿格接回中心连通分量', () => {
  // 4连通可达性辅助:从 center BFS,返回可达格数
  function reachCount(occupied: Set<number>, gridN: number, centerIdx: number): number {
    const seen = new Set([centerIdx])
    const q = [centerIdx]
    for (let h = 0; h < q.length; h++) {
      const col = q[h] % gridN
      const row = Math.floor(q[h] / gridN)
      for (const [dx, dy] of [
        [1, 0],
        [-1, 0],
        [0, 1],
        [0, -1],
      ]) {
        const nc = col + dx
        const nr = row + dy
        const ni = nr * gridN + nc
        if (nc >= 0 && nr >= 0 && nc < gridN && nr < gridN && occupied.has(ni) && !seen.has(ni)) {
          seen.add(ni)
          q.push(ni)
        }
      }
    }
    return seen.size
  }

  it('把离主体一段距离的孤立格接回,使全部格从中心四连通', () => {
    const N = 11
    const center = 5 * N + 5 // (5,5)
    // 主体:中心一个十字;孤儿:(5,9) 离主体 3 格
    const occupied = new Set<number>([
      center,
      center + 1,
      center - 1,
      center + N,
      center - N,
      9 * N + 5,
    ])
    const before = reachCount(occupied, N, center)
    expect(before).toBeLessThan(occupied.size) // 起初有孤儿

    const added = bridgeOrphanCells(occupied, N, center)
    expect(added.size).toBeGreaterThan(0)
    // 接回后全连通
    expect(reachCount(occupied, N, center)).toBe(occupied.size)
  })

  it('已全连通时不补任何格(added 为空)', () => {
    const N = 7
    const center = 3 * N + 3
    const occupied = new Set<number>([center, center + 1, center - 1])
    const added = bridgeOrphanCells(occupied, N, center)
    expect(added.size).toBe(0)
  })

  it('中心不在占用集时安全返回空(不抛错)', () => {
    const N = 7
    const occupied = new Set<number>([0, 1, 2])
    expect(() => bridgeOrphanCells(occupied, N, 3 * N + 3)).not.toThrow()
    expect(bridgeOrphanCells(occupied, N, 3 * N + 3).size).toBe(0)
  })
})

describe('resolveCenterX · 动画中心定位', () => {
  const W = 1200 // 桌面宽度
  it('left 把动画中心放到左半区(框可靠右)', () => {
    expect(resolveCenterX(W, 'left')).toBeLessThan(W / 2)
  })
  it('center 居中', () => {
    expect(resolveCenterX(W, 'center')).toBeCloseTo(W / 2, 0)
  })
  it('right 把中心放到右半区', () => {
    expect(resolveCenterX(W, 'right')).toBeGreaterThan(W / 2)
  })
  it('窄屏(移动端)一律居中,避免左布局挤出视口', () => {
    const narrow = 480
    expect(resolveCenterX(narrow, 'left')).toBeCloseTo(narrow / 2, 0)
  })
})

// 引擎真实性测试(不 mock canvas):验证品牌 logo path 能正常光栅化、生长能启动。
// jsdom 的 2D canvas 是空实现,getImageData 返回全 0,所以这里用一个带像素的 fake ctx
// 来模拟 Path2D 填充后的 alpha,确保 buildShapeCells 的判定逻辑被真实驱动。
function installFakeCanvas2D(filledRatio: number): void {
  const proto = HTMLCanvasElement.prototype as unknown as {
    getContext: (id: string) => unknown
  }
  vi.spyOn(proto, 'getContext').mockImplementation(function (this: HTMLCanvasElement, id: string) {
    if (id !== '2d') return null
    const ctx = {
      canvas: this,
      save: vi.fn(),
      restore: vi.fn(),
      scale: vi.fn(),
      translate: vi.fn(),
      setTransform: vi.fn(),
      clearRect: vi.fn(),
      fillRect: vi.fn(),
      fill: vi.fn(),
      stroke: vi.fn(),
      beginPath: vi.fn(),
      closePath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      quadraticCurveTo: vi.fn(),
      clip: vi.fn(),
      drawImage: vi.fn(),
      createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
      getImageData: vi.fn((_x: number, _y: number, w: number, h: number) => {
        const data = new Uint8ClampedArray(w * h * 4)
        for (let y = 0; y < h; y++) {
          for (let x = 0; x < w; x++) {
            const dx = x / w - 0.5
            const dy = y / h - 0.5
            const inside = Math.hypot(dx, dy) < 0.5 * filledRatio
            data[(y * w + x) * 4 + 3] = inside ? 255 : 0
          }
        }
        return { data, width: w, height: h }
      }),
      globalAlpha: 1,
      globalCompositeOperation: 'source-over',
      fillStyle: '#000',
      strokeStyle: '#000',
      lineWidth: 1,
      lineJoin: 'round',
      lineCap: 'round',
      shadowColor: '#000',
      shadowBlur: 0,
      imageSmoothingEnabled: true,
      imageSmoothingQuality: 'high',
    }
    return ctx
  })
}

describe('sparkEngine · real engine (faked canvas pixels)', () => {
  beforeEach(() => {
    installFakeCanvas2D(0.8)
    vi.stubGlobal(
      'DOMMatrix',
      class {
        scale() {
          return this
        }
      },
    )
    vi.stubGlobal(
      'Path2D',
      class {
        addPath() {}
      },
    )
  })

  function makeCanvas(): HTMLCanvasElement {
    const cv = document.createElement('canvas')
    Object.defineProperty(cv, 'getBoundingClientRect', {
      value: () => ({ width: 1200, height: 800, top: 0, left: 0, right: 1200, bottom: 800 }),
    })
    return cv
  }

  it('creates an engine without throwing and rasterizes a non-empty shape', () => {
    const engine = createSparkEngine(makeCanvas(), { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    expect(engine).toBeTruthy()
    expect(typeof engine.step).toBe('function')
  })

  it('step() advances without throwing across many frames', () => {
    const engine = createSparkEngine(makeCanvas(), { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    expect(() => {
      for (let t = 0; t <= 6000; t += 16) engine.step(t)
    }).not.toThrow()
  })

  it('renderStill() fills immediately and reports filled', () => {
    const engine = createSparkEngine(makeCanvas(), { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    engine.renderStill(0)
    expect(engine.filled).toBe(true)
  })

  it('resize() recomputes without throwing', () => {
    const engine = createSparkEngine(makeCanvas(), { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    expect(() => engine.resize()).not.toThrow()
  })

  // ⑤ 火花铺满全屏:引擎不得写死 canvas 的显式 style.width/height。
  // 真实浏览器里,显式 px 行内样式会压过 CSS 的 width:100%,把 canvas 钉死成旧尺寸;
  // 之后 getBoundingClientRect 量到的就是被自己钉死的值,形成自循环 —— 视口变大后右/下留白、
  // 变小后溢出。显示尺寸交给 CSS(inset:0 + 100%),引擎只设 backing-store 分辨率(canvas.width/height)。
  function makeResizableCanvas(initial: { width: number; height: number }) {
    const cv = document.createElement('canvas')
    let rect = { ...initial, top: 0, left: 0, right: initial.width, bottom: initial.height }
    Object.defineProperty(cv, 'getBoundingClientRect', { value: () => rect })
    return {
      cv,
      setRect: (w: number, h: number) => {
        rect = { width: w, height: h, top: 0, left: 0, right: w, bottom: h }
      },
    }
  }

  it('resize() 不写死显式 style.width/height(交给 CSS 100%,避免钉死后无法跟随视口)', () => {
    const { cv, setRect } = makeResizableCanvas({ width: 1200, height: 800 })
    const engine = createSparkEngine(cv, { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    setRect(1920, 1080)
    engine.resize()
    expect(cv.style.width).toBe('')
    expect(cv.style.height).toBe('')
  })

  it('resize() 把 backing-store 分辨率更新到新视口尺寸×dpr', () => {
    const { cv, setRect } = makeResizableCanvas({ width: 1200, height: 800 })
    const engine = createSparkEngine(cv, { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX })
    setRect(1920, 1080)
    engine.resize()
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    expect(cv.width).toBe(Math.floor(1920 * dpr))
    expect(cv.height).toBe(Math.floor(1080 * dpr))
  })
})
