// 播放处理器：接收任意采样率 PCM → 重采样到 AudioContext 采样率 → 输出
// 主线程通过 port.postMessage({samples: Float32Array, rate: number}) 传入
// 带 150ms 预缓冲：网络/服务端出帧有抖动时先垫住，避免每个空档都变成"断断续续"
class PlayerProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.queue = [];        // 待播放帧 {s, rate}
        this.cur = null;        // 当前播放帧
        this.pos = 0;           // 当前帧内消费位置（输入采样域）
        this.bufferedMs = 0;    // 已缓冲但尚未播放的音频时长
        this.playing = false;   // 是否已越过预缓冲开始播放
        this.underruns = 0;     // 欠载次数（缓冲被播空）
        this.preBufferMs = 150; // 预缓冲时长
        this.dbgPeak = 0;
        this.dbgCnt = 0;
        this.dbgEvery = Math.max(1, Math.round(sampleRate / 128)); // 约 1 秒
        this.port.onmessage = (e) => {
            const d = e.data;
            if (d && d.samples) {
                const rate = d.rate || 24000;
                this.queue.push({ s: d.samples, rate: rate });
                this.bufferedMs += d.samples.length / rate * 1000;
            }
        };
    }
    process(inputs, outputs) {
        const out = outputs[0];
        if (!out || out.length === 0) return true;
        const outCh = out[0];
        const n = outCh.length;
        const msPerSample = 1000 / sampleRate;
        for (let i = 0; i < n; i++) {
            if (!this.cur) {
                if (!this.playing) {
                    // 缓冲没到预缓冲量先静音，避免刚收到一两帧就开始播、随后又断
                    if (this.bufferedMs < this.preBufferMs) break;
                    this.playing = true;
                }
                if (this.queue.length === 0) {
                    this.playing = false;
                    this.underruns++;
                    break;
                }
                this.cur = this.queue.shift();
                this.pos = 0;
            }
            const s = this.cur.s;
            const idx = Math.floor(this.pos);
            let v = 0;
            if (idx < s.length) {
                const frac = this.pos - idx;
                v = (idx + 1 < s.length) ? s[idx] * (1 - frac) + s[idx + 1] * frac : s[idx];
            }
            outCh[i] = v;
            const a = v < 0 ? -v : v;
            if (a > this.dbgPeak) this.dbgPeak = a;
            this.pos += this.cur.rate / sampleRate;
            this.bufferedMs -= msPerSample;
            if (this.pos >= s.length) {
                this.pos -= s.length;
                this.cur = null;
            }
        }
        if (this.bufferedMs < 0) this.bufferedMs = 0;
        // 每约 1 秒报告一次播放状态（诊断）
        this.dbgCnt++;
        if (this.dbgCnt >= this.dbgEvery) {
            this.port.postMessage({
                dbg: 'play',
                peak: this.dbgPeak,
                queueMs: Math.round(this.bufferedMs),
                underruns: this.underruns
            });
            this.dbgPeak = 0;
            this.dbgCnt = 0;
        }
        return true;
    }
}
registerProcessor('player-processor', PlayerProcessor);
