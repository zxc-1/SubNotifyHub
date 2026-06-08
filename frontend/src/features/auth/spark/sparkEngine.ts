// features/auth/spark/sparkEngine.ts —— 火花递归生长动画引擎
// 移植自 recursive-self-improvement 动画,改造为纯引擎:
//  - 不碰 document.getElementById / 全局 resize(由 SparkField.vue 管生命周期)
//  - 目标轮廓由 logoPath + viewBox 参数注入(品牌可替换),取代写死的 Claude 火花路径
//  - 暴露 resize/step/renderStill/destroy;不自驱 requestAnimationFrame
// 视觉:浅色纸白底 + 陶土橙瓷砖,中心一点生长出 agent 填满 logo,再无限放大递归。

export type SparkAlign = 'left' | 'center' | 'right'

export interface SparkEngineOptions {
  logoPath: string
  viewBox: number
  align?: SparkAlign
}

// 把不与中心四连通的"孤儿"格沿网格直线接回主体,返回需补的格 index 集合。
// 火花从中心泛洪生长,只能填到可达格;轨道球/环尖等离主体差 1~2 格的细节会变孤儿、永远长不出来。
// 这里按最短曼哈顿路径补桥,补出的格正好充当"轨道连线",语义自洽,且通常只需极少格(实测 1 格)。
export function bridgeOrphanCells(
  occupied: Set<number>,
  gridN: number,
  centerIdx: number,
): Set<number> {
  const added = new Set<number>()
  if (!occupied.has(centerIdx)) return added
  const rc = (i: number): [number, number] => [i % gridN, Math.floor(i / gridN)]
  const reachable = (): Set<number> => {
    const seen = new Set<number>([centerIdx])
    const queue = [centerIdx]
    for (let head = 0; head < queue.length; head += 1) {
      const [col, row] = rc(queue[head])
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
          queue.push(ni)
        }
      }
    }
    return seen
  }
  for (let guard = 0; guard < gridN * gridN; guard += 1) {
    const reach = reachable()
    let orphan = -1
    for (const idx of occupied) {
      if (!reach.has(idx)) {
        orphan = idx
        break
      }
    }
    if (orphan < 0) break
    const [ox, oy] = rc(orphan)
    let best: [number, number] | null = null
    let bestDist = Infinity
    for (const idx of reach) {
      const [rx, ry] = rc(idx)
      const d = Math.abs(rx - ox) + Math.abs(ry - oy)
      if (d < bestDist) {
        bestDist = d
        best = [rx, ry]
      }
    }
    if (!best) break
    let [x, y] = [ox, oy]
    const [tx, ty] = best
    while (x !== tx || y !== ty) {
      if (Math.abs(tx - x) >= Math.abs(ty - y)) x += Math.sign(tx - x)
      else y += Math.sign(ty - y)
      const ni = y * gridN + x
      if (!occupied.has(ni)) {
        occupied.add(ni)
        added.add(ni)
      }
    }
  }
  return added
}

export interface SparkEngine {
  resize: () => void
  step: (time: number) => void
  renderStill: (time: number) => void
  get filled(): boolean
  destroy: () => void
}

const TILE_COLORS = ['#D97757', '#E08B6E', '#DD8263', '#E29478', '#D17A60', '#E6A085']
const SOLID_COLORS = ['#CE6C4C', '#C9694C', '#D17052', '#CB6B4E']
const PAPER = '#faf9f5'
const GRID = '#c9c6bc'

const DESKTOP_MIN_WIDTH = 992

// 动画生长中心的水平位置。窄屏一律居中;桌面 left=左半区(给右侧登录框让位)。
export function resolveCenterX(width: number, align: SparkAlign): number {
  if (width < DESKTOP_MIN_WIDTH) return 0.5 * width
  if (align === 'left') return 0.34 * width
  if (align === 'right') return 0.66 * width
  return 0.5 * width
}

function mulberry32(seed: number): () => number {
  return function random() {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function clamp(value: number, min = 0, max = 1): number {
  return Math.max(min, Math.min(max, value))
}

function easeOutCubic(value: number): number {
  return 1 - Math.pow(1 - clamp(value), 3)
}

function makeCanvas(size: number): HTMLCanvasElement {
  const item = document.createElement('canvas')
  item.width = size
  item.height = size
  return item
}

function roundedPath(
  context: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
): void {
  const r = Math.min(radius, width / 2, height / 2)
  context.beginPath()
  context.moveTo(x + r, y)
  context.lineTo(x + width - r, y)
  context.quadraticCurveTo(x + width, y, x + width, y + r)
  context.lineTo(x + width, y + height - r)
  context.quadraticCurveTo(x + width, y + height, x + width - r, y + height)
  context.lineTo(x + r, y + height)
  context.quadraticCurveTo(x, y + height, x, y + height - r)
  context.lineTo(x, y + r)
  context.quadraticCurveTo(x, y, x + r, y)
  context.closePath()
}

interface ShapeCell {
  idx: number
  gx: number
  gy: number
  dist: number
}

interface Agent {
  idx: number
  prev: number
  since: number
  bornAt: number
  dieAt: number
}

export function createSparkEngine(
  canvas: HTMLCanvasElement,
  opts: SparkEngineOptions,
): SparkEngine {
  const ctx = canvas.getContext('2d', { alpha: true }) as CanvasRenderingContext2D
  // 网格分辨率(必须为奇数,保证有正中心格)。19 → 简洁密实,最适配本引擎的生长观感。
  const GRID_N = 19
  const CENTER = (GRID_N - 1) / 2 // 中点行/列
  const CENTER_IDX = CENTER * GRID_N + CENTER // 网格中心格 index
  const TOTAL_CELLS = GRID_N * GRID_N
  const CELL_PX = 8 // 光栅化时每格的子像素边长
  const MASK_PX = GRID_N * CELL_PX // 轮廓光栅化画布边长
  const CELL_FILL_THRESHOLD = CELL_PX * CELL_PX * 0.18 // 单格判定"实心"的子像素阈值

  const state = {
    width: 0,
    height: 0,
    dpr: 1,
    baseScale: 1,
    centerX: 0,
    centerY: 0,
    cycle: 0,
    phaseCycles: 3,
    cells: new Map<number, number>(),
    agents: [] as Agent[],
    lastTick: 0,
    startedAt: 0,
    doneAt: 0,
    ticks: 0,
    zoom: 0,
    zoomVelocity: 0,
    lastFrameTime: 0,
    // 生长是否填满。独立于 doneAt 时间戳(后者可能为 0,见 renderStill(0))。
    growthDone: false,
  }

  function neighbors(idx: number): number[] {
    const col = idx % GRID_N
    const row = Math.floor(idx / GRID_N)
    const result: number[] = []
    for (const [dx, dy] of [
      [1, 0],
      [-1, 0],
      [0, 1],
      [0, -1],
    ]) {
      const nextCol = col + dx
      const nextRow = row + dy
      const next = nextRow * GRID_N + nextCol
      if (
        nextCol >= 0 &&
        nextRow >= 0 &&
        nextCol < GRID_N &&
        nextRow < GRID_N &&
        shapeSet.has(next)
      ) {
        result.push(next)
      }
    }
    return result
  }

  function buildShapeCells(): ShapeCell[] {
    const mask = makeCanvas(MASK_PX)
    const maskContext = mask.getContext('2d', {
      willReadFrequently: true,
    }) as CanvasRenderingContext2D
    const path = new Path2D(opts.logoPath)
    const normalized = new Path2D()
    normalized.addPath(path, new DOMMatrix().scale(1 / opts.viewBox, 1 / opts.viewBox))
    maskContext.save()
    maskContext.scale(MASK_PX, MASK_PX)
    maskContext.fillStyle = '#000'
    maskContext.fill(normalized)
    maskContext.globalCompositeOperation = 'destination-out'
    maskContext.lineWidth = 0.025
    maskContext.lineJoin = 'round'
    maskContext.strokeStyle = '#000'
    maskContext.stroke(normalized)
    maskContext.restore()

    const pixels = maskContext.getImageData(0, 0, MASK_PX, MASK_PX).data
    const cells: ShapeCell[] = []
    for (let row = 0; row < GRID_N; row += 1) {
      for (let col = 0; col < GRID_N; col += 1) {
        let filledPx = 0
        for (let py = 0; py < CELL_PX; py += 1) {
          for (let px = 0; px < CELL_PX; px += 1) {
            const alpha = pixels[((row * CELL_PX + py) * MASK_PX + (col * CELL_PX + px)) * 4 + 3]
            if (alpha > 8) filledPx += 1
          }
        }
        if (filledPx >= CELL_FILL_THRESHOLD) {
          const dx = col - CENTER
          const dy = row - CENTER
          cells.push({ idx: row * GRID_N + col, gx: col, gy: row, dist: Math.hypot(dx, dy) })
        }
      }
    }
    // 把离主体差几格的细节(轨道球/环尖)接回中心连通分量,确保火花能从中心生长铺满整个轮廓。
    const occupied = new Set(cells.map((cell) => cell.idx))
    const bridged = bridgeOrphanCells(occupied, GRID_N, CENTER_IDX)
    for (const idx of bridged) {
      const col = idx % GRID_N
      const row = Math.floor(idx / GRID_N)
      cells.push({ idx, gx: col, gy: row, dist: Math.hypot(col - CENTER, row - CENTER) })
    }
    cells.sort((a, b) => a.dist - b.dist || a.idx - b.idx)
    return cells
  }

  const shapeCells = buildShapeCells()
  const shapeSet = new Set(shapeCells.map((cell) => cell.idx))

  const totalReachable = (() => {
    if (!shapeSet.has(CENTER_IDX)) return shapeCells.length || 1
    const seen = new Set([CENTER_IDX])
    const queue = [CENTER_IDX]
    for (let head = 0; head < queue.length; head += 1) {
      for (const next of neighbors(queue[head])) {
        if (!seen.has(next)) {
          seen.add(next)
          queue.push(next)
        }
      }
    }
    return seen.size || shapeCells.length
  })()

  let random = mulberry32(0xc1a0de)

  function makeTexture(seed: number): HTMLCanvasElement {
    const rand = mulberry32(9301 * seed + 49297)
    const tile = makeCanvas(128)
    const tc = tile.getContext('2d') as CanvasRenderingContext2D
    tc.globalAlpha = 0.9
    tc.fillStyle = TILE_COLORS[Math.floor(rand() * TILE_COLORS.length)]
    tc.fillRect(0, 0, 128, 128)
    for (let i = 0; i < 5; i += 1) {
      const x = 128 * rand()
      const y = 128 * rand()
      const radius = 128 * (0.25 + 0.35 * rand())
      const gradient = tc.createRadialGradient(x, y, 0, x, y, radius)
      gradient.addColorStop(0, TILE_COLORS[Math.floor(rand() * TILE_COLORS.length)])
      gradient.addColorStop(1, 'rgba(0,0,0,0)')
      tc.globalAlpha = 0.14 + 0.14 * rand()
      tc.fillStyle = gradient
      tc.fillRect(0, 0, 128, 128)
    }
    tc.globalAlpha = 0.07
    for (let i = 0; i < 220; i += 1) {
      const size = 1 + 2 * rand()
      tc.fillStyle = TILE_COLORS[Math.floor(rand() * TILE_COLORS.length)]
      tc.fillRect(128 * rand(), 128 * rand(), size, size)
    }
    tc.globalAlpha = 0.14
    tc.strokeStyle = '#CF6E50'
    tc.lineWidth = 6.4
    tc.shadowColor = '#CF6E50'
    tc.shadowBlur = 12.8
    roundedPath(tc, 8.96, 8.96, 110.08, 110.08, 25.6)
    tc.stroke()
    tc.shadowBlur = 0
    tc.globalAlpha = 1
    tc.globalCompositeOperation = 'destination-in'
    tc.fillStyle = '#000'
    tc.beginPath()
    const wobbleA = rand() * Math.PI * 2
    const wobbleB = rand() * Math.PI * 2
    const wobbleC = rand() * Math.PI * 2
    for (let step = 0; step <= 56; step += 1) {
      const angle = (step / 56) * Math.PI * 2
      const cos = Math.cos(angle)
      const sin = Math.sin(angle)
      const squareRadius = 1 / Math.pow(cos ** 4 + sin ** 4, 0.25)
      const radius =
        squareRadius *
        58.88 *
        (1 +
          0.03 * Math.sin(3 * angle + wobbleA) +
          0.018 * Math.sin(7 * angle + wobbleB) +
          0.01 * Math.sin(11 * angle + wobbleC))
      const x = 64 + cos * radius
      const y = 64 + sin * radius
      if (step === 0) tc.moveTo(x, y)
      else tc.lineTo(x, y)
    }
    tc.closePath()
    tc.fill()
    tc.globalCompositeOperation = 'source-over'
    return tile
  }

  function makeMipMaps(source: HTMLCanvasElement): HTMLCanvasElement[] {
    const levels = [source]
    let current = source
    while (current.width > 38) {
      const nextSize = Math.max(19, current.width >> 1)
      const next = makeCanvas(nextSize)
      const nc = next.getContext('2d') as CanvasRenderingContext2D
      nc.imageSmoothingEnabled = true
      nc.imageSmoothingQuality = 'high'
      nc.drawImage(current, 0, 0, nextSize, nextSize)
      levels.push(next)
      current = next
    }
    return levels
  }

  function pickMipMap(levels: HTMLCanvasElement[], size: number): HTMLCanvasElement {
    for (let i = levels.length - 1; i >= 0; i -= 1) {
      if (levels[i].width >= size) return levels[i]
    }
    return levels[0]
  }

  function drawTexture(
    context: CanvasRenderingContext2D,
    x: number,
    y: number,
    size: number,
    seed: number,
  ): void {
    const texture = textures[seed % textures.length]
    context.save()
    context.translate(x + size / 2, y + size / 2)
    context.scale((seed >> 4) & 1 ? -1 : 1, (seed >> 5) & 1 ? -1 : 1)
    context.drawImage(texture, -size / 2, -size / 2, size, size)
    context.restore()
  }

  function makeGridOrder(seed: number): Array<{ gx: number; gy: number }> {
    const rand = mulberry32((0x9e3779b1 * seed) >>> 0)
    const index = (x: number, y: number): number => GRID_N * y + x
    const added = new Set<number>()
    const cells: Array<{ gx: number; gy: number }> = []
    const frontier: Array<{ gx: number; gy: number }> = []
    const add = (x: number, y: number): boolean => {
      const idx = index(x, y)
      if (added.has(idx)) return false
      added.add(idx)
      cells.push({ gx: x, gy: y })
      return true
    }
    const addFrontier = (x: number, y: number): void => {
      for (const [dx, dy] of [
        [1, 0],
        [-1, 0],
        [0, 1],
        [0, -1],
      ]) {
        const nextX = x + dx
        const nextY = y + dy
        if (
          nextX >= 0 &&
          nextY >= 0 &&
          nextX < GRID_N &&
          nextY < GRID_N &&
          !added.has(index(nextX, nextY))
        ) {
          frontier.push({ gx: nextX, gy: nextY })
        }
      }
    }
    add(CENTER, CENTER)
    for (let arm = 0; arm < 5 + Math.floor(3 * rand()); arm += 1) {
      let x = CENTER
      let y = CENTER
      for (let step = 0; step < 2 * GRID_N; step += 1) {
        const options = [
          [1, 0],
          [-1, 0],
          [0, 1],
          [0, -1],
        ].filter(([dx, dy]) => {
          const nextX = x + dx
          const nextY = y + dy
          return (
            nextX >= 0 &&
            nextY >= 0 &&
            nextX < GRID_N &&
            nextY < GRID_N &&
            !added.has(index(nextX, nextY))
          )
        })
        if (!options.length) break
        let chosen = options[0]
        let score = -Infinity
        for (const option of options) {
          const optionScore =
            Math.hypot(x + option[0] - CENTER, y + option[1] - CENTER) + 1.2 * rand()
          if (optionScore > score) {
            score = optionScore
            chosen = option
          }
        }
        x += chosen[0]
        y += chosen[1]
        add(x, y)
        if (x === 0 || y === 0 || x === GRID_N - 1 || y === GRID_N - 1) break
      }
    }
    for (const cell of cells) addFrontier(cell.gx, cell.gy)
    while (cells.length < TOTAL_CELLS && frontier.length) {
      const picked = Math.floor(rand() * frontier.length)
      const next = frontier[picked]
      frontier[picked] = frontier[frontier.length - 1]
      frontier.pop()
      if (next && add(next.gx, next.gy)) addFrontier(next.gx, next.gy)
    }
    return cells
  }

  function makeGridSprite(
    size: number,
    order: Array<{ gx: number; gy: number }>,
    count: number,
    seed: number,
  ): HTMLCanvasElement {
    const sprite = makeCanvas(size)
    const sc = sprite.getContext('2d') as CanvasRenderingContext2D
    const gap = size / GRID_N
    const tileSize = 0.78 * gap
    const offset = (gap - tileSize) / 2
    for (let i = 0; i < count && i < order.length; i += 1) {
      const cell = order[i]
      const textureSeed = (0x466f45d * cell.gx) ^ (0x127409f * cell.gy) ^ ((0x4f9ffb7 * seed) >>> 0)
      drawTexture(sc, cell.gx * gap + offset, cell.gy * gap + offset, tileSize, textureSeed >>> 0)
    }
    sc.globalCompositeOperation = 'destination-in'
    sc.fillStyle = '#000'
    roundedPath(sc, 0, 0, size, size, 0.18 * size)
    sc.fill()
    return sprite
  }

  function makeSolidTile(seed: number): HTMLCanvasElement {
    const rand = mulberry32((0x165667b1 * seed) >>> 0)
    const tile = makeCanvas(152)
    const tc = tile.getContext('2d') as CanvasRenderingContext2D
    roundedPath(tc, 0, 0, 152, 152, 27.36)
    tc.fillStyle = SOLID_COLORS[seed % SOLID_COLORS.length]
    tc.fill()
    tc.save()
    tc.clip()
    for (let i = 0; i < 4; i += 1) {
      const x = 152 * rand()
      const y = 152 * rand()
      const radius = 152 * (0.35 + 0.35 * rand())
      const gradient = tc.createRadialGradient(x, y, 0, x, y, radius)
      gradient.addColorStop(0, SOLID_COLORS[Math.floor(rand() * SOLID_COLORS.length)])
      gradient.addColorStop(1, 'rgba(0,0,0,0)')
      tc.globalAlpha = 0.22
      tc.fillStyle = gradient
      tc.fillRect(0, 0, 152, 152)
    }
    tc.restore()
    tc.globalAlpha = 1
    return tile
  }

  interface TileSet {
    full: HTMLCanvasElement[]
    flip: HTMLCanvasElement[]
    solid: HTMLCanvasElement
  }

  function makeTileSet(seed: number): TileSet {
    const order = makeGridOrder(seed)
    return {
      full: makeMipMaps(makeGridSprite(608, order, TOTAL_CELLS, seed)),
      flip: Array.from({ length: 8 }, (_, frame) =>
        makeGridSprite(152, order, Math.ceil(((frame + 1) / 8) * TOTAL_CELLS), seed),
      ),
      solid: makeSolidTile(seed),
    }
  }

  const textures = Array.from({ length: 12 }, (_, index) => makeTexture(index + 1))
  const tileSprites = Array.from({ length: 8 }, (_, index) => makeTileSet(index + 1))
  const agentSprite = makeMipMaps(makeGridSprite(608, shapeCells, shapeCells.length, 199))
  const zoomSpan = Math.log(GRID_N / 0.78)

  function spawnAgent(idx: number, time: number, instant = false): void {
    state.agents.push({ idx, prev: idx, since: time, bornAt: instant ? -Infinity : time, dieAt: 0 })
  }

  function resetAnimation(time: number, final = false, restart = true): void {
    if (restart) {
      random = mulberry32(0xc1a0de)
      state.cycle = final ? state.phaseCycles - 1 : 0
      state.zoom = (state.cycle + (final ? 0.3 : -0.04)) * zoomSpan
      state.zoomVelocity = 0
    }
    state.cells = new Map()
    state.agents = []
    state.startedAt = time
    state.lastTick = time
    state.doneAt = 0
    state.growthDone = false
    state.ticks = 0
    state.lastFrameTime = time
    if (final) {
      for (const cell of shapeCells) state.cells.set(cell.idx, time - 2400)
      state.doneAt = time
      state.growthDone = true
    } else {
      spawnAgent(CENTER_IDX, time, true)
    }
  }

  function frontierCells(liveSet: Set<number>): number[] {
    const frontier: number[] = []
    const seen = new Set<number>()
    for (const idx of state.cells.keys()) {
      for (const next of neighbors(idx)) {
        if (!state.cells.has(next) && !liveSet.has(next) && !seen.has(next)) {
          seen.add(next)
          frontier.push(next)
        }
      }
    }
    return frontier
  }

  function advanceGrowth(time: number): void {
    if (state.doneAt) return
    while (time - state.lastTick >= 450) {
      state.lastTick += 450
      state.ticks += 1
      const tickTime = state.lastTick
      const liveSet = new Set(state.agents.filter((a) => !a.dieAt).map((a) => a.idx))
      const nextAgents: Agent[] = []
      for (const agent of state.agents) {
        if (agent.dieAt) {
          if (tickTime - agent.dieAt < 350) nextAgents.push(agent)
          continue
        }
        const options = neighbors(agent.idx).filter(
          (idx) => !state.cells.has(idx) && !liveSet.has(idx),
        )
        state.cells.set(agent.idx, tickTime)
        if (!options.length) {
          agent.dieAt = tickTime
          nextAgents.push(agent)
          continue
        }
        const next = options[Math.floor(random() * options.length)]
        agent.prev = agent.idx
        agent.idx = next
        agent.since = tickTime
        liveSet.add(next)
        nextAgents.push(agent)
      }
      state.agents = nextAgents
      const active = state.agents.filter((a) => !a.dieAt).length
      const frontier = frontierCells(liveSet)
      const phaseCycle = state.cycle % state.phaseCycles
      const speed = 7 / (1 + 0.25 * phaseCycle)
      const targetAgents = Math.min(48, Math.max(1, Math.floor((state.ticks / speed) ** 2)))
      for (let count = active; count < targetAgents && frontier.length; count += 1) {
        const picked = Math.floor(random() * frontier.length)
        const idx = frontier[picked]
        frontier[picked] = frontier[frontier.length - 1]
        frontier.pop()
        spawnAgent(idx, tickTime, false)
        liveSet.add(idx)
      }
      if (!frontier.length && !state.agents.some((a) => !a.dieAt)) {
        state.doneAt = tickTime
        state.growthDone = true
        break
      }
    }
  }

  function drawGrid(originX: number, originY: number, spacing: number, opacity: number): void {
    if (spacing < 2 || (state.width / spacing + 2) * (state.height / spacing + 2) > 12000) return
    const visible = clamp((spacing - 2) / 7)
    const alpha = (0.45 + 0.45 * Math.min(1, spacing / 90)) * opacity * visible
    if (alpha < 0.01) return
    const startX = (((originX + spacing / 2) % spacing) + spacing) % spacing
    const startY = (((originY + spacing / 2) % spacing) + spacing) % spacing
    ctx.fillStyle = GRID
    ctx.globalAlpha = alpha
    for (let y = startY; y <= state.height; y += spacing) {
      for (let x = startX; x <= state.width; x += spacing) {
        ctx.fillRect(x - 1, y - 1, 2, 2)
      }
    }
    ctx.globalAlpha = 1
  }

  function cellPosition(idx: number, scale: number): [number, number] {
    const unit = scale / GRID_N
    return [
      state.centerX + 2 * unit * ((idx % GRID_N) - CENTER),
      state.centerY + 2 * unit * (Math.floor(idx / GRID_N) - CENTER),
    ]
  }

  function drawSprite(sprite: HTMLCanvasElement, x: number, y: number, size: number): void {
    if (size < 0.4) return
    ctx.drawImage(sprite, x - size / 2, y - size / 2, size, size)
  }

  function drawCells(time: number, scale: number): void {
    const unit = scale / GRID_N
    if (unit < 0.4) return
    const size = 2 * unit * 0.78
    for (const [idx, born] of state.cells) {
      const [x, y] = cellPosition(idx, scale)
      const spriteSet = tileSprites[idx % tileSprites.length]
      const age = time - born
      if (age < 700) {
        const frame = Math.min(7, Math.max(0, Math.floor((age / 700) * 8)))
        drawSprite(spriteSet.flip[frame], x, y, size)
      } else {
        if (age < 2300) drawSprite(pickMipMap(spriteSet.full, size * state.dpr), x, y, size)
        const solidAlpha = clamp((age - 700) / 1600)
        if (solidAlpha > 0) {
          ctx.globalAlpha = solidAlpha
          drawSprite(spriteSet.solid, x, y, size)
          ctx.globalAlpha = 1
        }
      }
    }
  }

  function drawAgents(time: number, scale: number): void {
    const unit = scale / GRID_N
    if (unit < 0.4) return
    for (const agent of state.agents) {
      const travel = easeOutCubic((time - agent.since) / 450)
      const [fromX, fromY] = cellPosition(agent.prev, scale)
      const [toX, toY] = cellPosition(agent.idx, scale)
      const x = fromX + (toX - fromX) * travel
      const y = fromY + (toY - fromY) * travel
      let alpha = 1
      if (agent.dieAt) alpha = Math.pow(1 - clamp((time - agent.dieAt) / 350), 2)
      else alpha = 1 - Math.pow(1 - clamp((time - agent.bornAt) / 350), 3)
      if (alpha <= 0) continue
      ctx.globalAlpha = alpha
      drawSprite(pickMipMap(agentSprite, 2 * unit * 0.78 * state.dpr), x, y, 2 * unit * 0.78)
      ctx.globalAlpha = 1
    }
  }

  function updateZoom(time: number): void {
    const filledRatio = clamp(state.cells.size / totalReachable)
    const phaseTarget = -0.04 + 0.34 * filledRatio
    const target = (state.cycle + (state.doneAt ? 1 : phaseTarget)) * zoomSpan
    const elapsed = state.lastFrameTime ? Math.min(50, time - state.lastFrameTime) : 16
    state.lastFrameTime = time
    const steps = Math.max(1, Math.ceil(elapsed / 12))
    const stepDt = elapsed / steps
    for (let i = 0; i < steps; i += 1) {
      const force = 0.00000081 * (target - state.zoom) - 0.00153 * state.zoomVelocity
      state.zoomVelocity += force * stepDt
      state.zoom += state.zoomVelocity * stepDt
    }
  }

  function normalizeCycleWindow(): void {
    if (state.cycle < 24) return
    const shift = 12
    state.cycle -= shift
    state.zoom -= shift * zoomSpan
  }

  function paint(time: number): void {
    ctx.clearRect(0, 0, state.width, state.height)
    ctx.fillStyle = PAPER
    ctx.fillRect(0, 0, state.width, state.height)
    updateZoom(time)
    const scale = state.baseScale * Math.exp(state.cycle * zoomSpan - state.zoom)
    const spacing = (scale / GRID_N) * 2
    drawGrid(state.centerX, state.centerY, spacing, 1)
    drawGrid(state.centerX, state.centerY, (0.78 * spacing) / GRID_N, 1)
    drawCells(time, scale)
    drawAgents(time, scale)
  }

  function resize(): void {
    const rect = canvas.getBoundingClientRect()
    state.dpr = Math.min(window.devicePixelRatio || 1, 2)
    state.width = Math.max(1, Math.floor(rect.width || window.innerWidth))
    state.height = Math.max(1, Math.floor(rect.height || window.innerHeight))
    canvas.width = Math.floor(state.width * state.dpr)
    canvas.height = Math.floor(state.height * state.dpr)
    // 显示尺寸交给 CSS(.spark-field width/height 100%);不写显式 px 行内样式,
    // 否则首次测量值会把 canvas 钉死,视口变化后 getBoundingClientRect 永远读到旧值 → 留白/溢出。
    ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0)
    const desktop = state.width >= DESKTOP_MIN_WIDTH
    state.centerX = resolveCenterX(state.width, opts.align ?? 'right')
    state.centerY = desktop ? 0.5 * state.height : 0.62 * state.height
    state.baseScale = desktop
      ? 0.58 * Math.min(0.6 * state.width, state.height)
      : 0.5 * Math.min(0.92 * state.width, 0.62 * state.height)
  }

  function step(time: number): void {
    advanceGrowth(time)
    if (state.doneAt && time - state.doneAt >= 500) {
      state.cycle += 1
      normalizeCycleWindow()
      resetAnimation(time, false, false)
    }
    paint(time)
  }

  function renderStill(time: number): void {
    resetAnimation(time, true)
    paint(time)
  }

  function destroy(): void {
    state.cells.clear()
    state.agents = []
  }

  // 初始化:从中心一点开始生长
  resize()
  resetAnimation(0, false)

  return {
    resize,
    step,
    renderStill,
    get filled(): boolean {
      return state.growthDone
    },
    destroy,
  }
}
