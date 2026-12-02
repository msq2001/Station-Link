// 录音处理器：麦克风 → 直通回放（侧音）+ 二阶低通（约 7kHz）+ 抽取降采样 16kHz 帧输出
// 旧实现用固定系数 0.35 的一阶低通，实际截止只有约 3kHz，平板/远场麦会把辅音削掉，
// 小智 ASR 容易听成"断断续续"。这里改成按实际采样率计算的二阶低通，保留语音清晰度。
class RecorderProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.targetRate = 16000;
        this.frameSamples = 960; // 60ms @ 16kHz
        this.step = this.targetRate / sampleRate; // 每个输入样本对应的输出样本数（48k→16k 为 1/3）
        this.buf = new Float32Array(this.frameSamples * 2);
        this.bufLen = 0;
        this.acc = 0;         // 输出相位累积（范围 [0,1)，跨 quantum 保留）

        // RBJ lowpass：fc=7kHz、Q=0.707，按 AudioContext 实际采样率计算
        const fc = Math.min(7000, sampleRate * 0.45);
        const w0 = 2 * Math.PI * fc / sampleRate;
        const cosw = Math.cos(w0);
        const alpha = Math.sin(w0) / (2 * 0.707);
        const a0 = 1 + alpha;
        this.b0 = ((1 - cosw) / 2) / a0;
        this.b1 = (1 - cosw) / a0;
        this.b2 = this.b0;
        this.a1 = (-2 * cosw) / a0;
        this.a2 = (1 - alpha) / a0;
        // 直接 II 型转置状态
        this.z1 = 0;
        this.z2 = 0;

        this.recOn = false;   // 是否正在录音（仅控制侧音）
        this.playbackOn = false; // 录音回放（侧音）默认关，防止回声干扰录音
        this.port.onmessage = (e) => {
            const d = e.data;
            if (d && d.cmd === 'rec') this.recOn = d.on;
            else if (d && d.cmd === 'playback') this.playbackOn = d.on;
        };
    }
    process(inputs, outputs) {
        const input = inputs[0];
        const out = outputs[0];
        if (!input || !input[0] || input[0].length === 0) return true;
        const ch = input[0];
        // 录音中且勾选回放时，放大输出到扬声器（侧音），避免跨线程导致的卡顿
        if (out && out[0] && this.recOn && this.playbackOn) {
            const o = out[0];
            for (let i = 0; i < ch.length && i < o.length; i++) {
                let v = ch[i] * 2.0; // 侧音放大 2 倍，补偿低增益麦克风
                if (v > 1) v = 1; else if (v < -1) v = -1;
                o[i] = v;
            }
        }
        // 二阶低通 + 累积器抽取：按输入样本循环，每满 1 个输出样本写入缓冲，避免负索引
        for (let i = 0; i < ch.length; i++) {
            const x = ch[i];
            const y = this.b0 * x + this.z1;
            this.z1 = this.b1 * x - this.a1 * y + this.z2;
            this.z2 = this.b2 * x - this.a2 * y;
            this.acc += this.step;
            if (this.acc >= 1.0) {
                this.acc -= 1.0;
                this.buf[this.bufLen++] = y;
                if (this.bufLen >= this.frameSamples) {
                    this.port.postMessage(this.buf.slice(0, this.frameSamples));
                    this.bufLen = 0;
                }
            }
        }
        return true;
    }
}
registerProcessor('recorder-processor', RecorderProcessor);
