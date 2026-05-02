// 简单可重复随机源（mock 用）
export function rngSeed(seed) {
    let s = seed | 0;
    return () => {
        s = (s * 9301 + 49297) % 233280;
        return s / 233280;
    };
}

export const rand = (arr) => arr[Math.floor(Math.random() * arr.length)];
