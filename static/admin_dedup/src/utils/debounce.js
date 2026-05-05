// utils/debounce.js —— debounce + throttle
export function debounce(fn, ms = 200) {
    let t;
    return function (...args) {
        clearTimeout(t);
        t = setTimeout(() => fn.apply(this, args), ms);
    };
}

export function throttle(fn, ms = 200) {
    let last = 0;
    let pending = null;
    return function (...args) {
        const now = Date.now();
        const remaining = ms - (now - last);
        if (remaining <= 0) {
            last = now;
            if (pending) { clearTimeout(pending); pending = null; }
            fn.apply(this, args);
        } else if (!pending) {
            pending = setTimeout(() => {
                last = Date.now();
                pending = null;
                fn.apply(this, args);
            }, remaining);
        }
    };
}
