// features/config/rapidSourceGuides.ts —— 手动填写时的「如何获取」步骤（电脑浏览器 + 开发者工具）
// 步骤里用反引号包住需要输入或复制的内容，界面渲染为可一键复制的代码；字段名与表单标签一致（「」）。

export interface ManualGuide {
  /** 官方网页版地址：在电脑浏览器登录后取材料 */
  site: string
  /** 有序步骤 */
  steps: string[]
  /** 自查：拿到的材料应该满足什么 */
  check?: string
  /** 补充说明 */
  note?: string
}

const NETWORK =
  '按 `F12` 打开开发者工具（Mac 按 `⌥⌘I`），切到「网络 / Network」面板，然后刷新页面。'
const CONSOLE_PASTE = '（Chrome 第一次粘贴会被拦截，先输入 `allow pasting` 回车）'
const XLUSER_REFRESH =
  "copy(JSON.parse(localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('credentials_')))).refresh_token)"
const XLUSER_CAPTCHA_STEPS = [
  NETWORK,
  '在筛选框输入 `captcha/init`，逐个点开请求的「载荷 / Payload」，找到 `meta` 里带 `captcha_sign` 的那一条（没有就打开任意文件夹再看）。',
  '把这条请求里的 `client_id` → 「客户端 ID」、`device_id` → 「设备 ID」，填到「高级字段」。',
  '再把 `meta` 里的四项填到「高级字段」：`captcha_sign` → 「验证签名」，`timestamp` → 「验证时间戳」，`client_version` → 「客户端版本」，`package_name` → 「客户端包名」。',
  `切到「控制台 / Console」，粘贴下面的命令回车，刷新令牌会复制到剪贴板，再粘贴到「刷新令牌」${CONSOLE_PASTE}：\`${XLUSER_REFRESH}\``,
]
const XLUSER_CHECK = '这些材料要来自同一次网页登录；退出登录或换浏览器后需要重新获取。'

const GUIDES: Record<string, ManualGuide> = {
  quark: {
    site: 'https://pan.quark.cn/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开夸克网盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `clouddrive`，点开任意一个请求。',
      '在「请求标头 / Request Headers」里找到 `Cookie`，复制冒号后的整段值，粘贴到「账号 Cookie」。',
    ],
    check: 'Cookie 里要能找到 `__pus`；没有说明拿到的是未登录的游客 Cookie，确认已登录后重试。',
  },
  uc: {
    site: 'https://drive.uc.cn/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开 UC 网盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `clouddrive`，点开任意一个请求。',
      '在「请求标头 / Request Headers」里找到 `Cookie`，复制冒号后的整段值，粘贴到「账号 Cookie」。',
    ],
    check: 'Cookie 里要能找到 `__pus`；没有说明拿到的是未登录的游客 Cookie，确认已登录后重试。',
  },
  baidu: {
    site: 'https://pan.baidu.com/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开百度网盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `api/list`，点开文件列表请求。',
      '在「请求标头 / Request Headers」里找到 `Cookie`，复制冒号后的整段值，粘贴到「账号 Cookie」。',
    ],
    check:
      'Cookie 里要同时有 `BDUSS` 和 `STOKEN`。它们是 HttpOnly，只能从请求标头复制，控制台读不到。',
  },
  pan123: {
    site: 'https://www.123pan.com/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开 123 云盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `api`，点开任意一个请求。',
      '在「请求标头 / Request Headers」里找到 `Authorization`，复制 `Bearer` 后面的那一串，粘贴到「访问令牌」。',
    ],
    check: '只粘贴 `Bearer` 后面的部分，不要带上 `Bearer` 本身。',
  },
  cloud189: {
    site: 'https://cloud.189.cn/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开天翼云盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `cloud.189.cn/api`，点开任意一个请求。',
      '在「请求标头 / Request Headers」里找到 `Cookie`，复制冒号后的整段值，粘贴到「账号 Cookie」。',
    ],
    check: 'Cookie 里要有 `COOKIE_LOGIN_USER`。',
    note: '「会话密钥」「会话密钥签名」只能通过扫码登录获得，网页版拿不到；只填 Cookie 时可以读取分享和直链下载，但直链不可用时无法保存副本兜底。',
  },
  thunder: {
    site: 'https://pan.xunlei.com/',
    steps: ['用电脑浏览器（Chrome / Edge）打开迅雷云盘网页版并登录。', ...XLUSER_CAPTCHA_STEPS],
    check: XLUSER_CHECK,
    note: '迅雷读取分享要用和设备绑定的验证签名，扫码登录拿到的令牌对不上这份材料，所以只能手动填写。',
  },
  pikpak: {
    site: 'https://mypikpak.com/drive/',
    steps: ['用电脑浏览器（Chrome / Edge）打开 PikPak 网页版并登录。', ...XLUSER_CAPTCHA_STEPS],
    check: XLUSER_CHECK,
    note: 'PikPak 读取分享要用和设备绑定的验证签名，扫码登录拿到的令牌对不上这份材料，所以只能手动填写。',
  },
  aliyun: {
    site: 'https://www.alipan.com/drive',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开阿里云盘网页版并登录。',
      '按 `F12` 打开开发者工具（Mac 按 `⌥⌘I`），切到「控制台 / Console」。',
      `粘贴下面的命令回车，刷新令牌会复制到剪贴板${CONSOLE_PASTE}：\`copy(JSON.parse(localStorage.getItem('token')).refresh_token)\``,
      '粘贴到「刷新令牌」即可，云盘 ID、用户 ID 会在使用时自动获取。',
    ],
    check:
      '命令报错时，到「应用 / Application」→「本地存储」里找 `token`，复制其中 `refresh_token` 的值。',
  },
  guangya: {
    site: 'https://www.guangyapan.com/',
    steps: [
      '用电脑浏览器（Chrome / Edge）打开光鸭网盘网页版并登录。',
      NETWORK,
      '在筛选框输入 `api.guangyapan.com`，点开任意一个请求。',
      '在「请求标头 / Request Headers」里找到 `Authorization`，复制 `Bearer` 后面的那一串，粘贴到「访问令牌」；如果有 `Did`，把它的值填到「高级字段」的「设备 ID」。',
    ],
    note: '访问令牌有效期较短，过期后需要重新获取；推荐直接用扫码登录。',
  },
}

export function manualGuide(providerId: string): ManualGuide | null {
  return GUIDES[providerId] ?? null
}

// 控制台命令（`copy(...)`）旁边给一键复制按钮；按键、字段名等短代码只做标记。
export function isConsoleCommand(code: string): boolean {
  return code.startsWith('copy(')
}

export interface GuideSegment {
  text: string
  code: boolean
}

// 反引号成对时切出代码片段；落单的反引号按原文保留。
export function guideSegments(text: string): GuideSegment[] {
  const segments: GuideSegment[] = []
  let rest = text
  while (rest) {
    const open = rest.indexOf('`')
    const close = open < 0 ? -1 : rest.indexOf('`', open + 1)
    if (close < 0) {
      segments.push({ text: rest, code: false })
      break
    }
    if (open > 0) segments.push({ text: rest.slice(0, open), code: false })
    segments.push({ text: rest.slice(open + 1, close), code: true })
    rest = rest.slice(close + 1)
  }
  return segments
}
