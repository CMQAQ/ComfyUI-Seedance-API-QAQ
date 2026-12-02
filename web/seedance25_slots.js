import { app } from "../../scripts/app.js";

// Seedance 2.5 动态渐进端口：每种素材默认展示 2 个空槽，连上最后一个时自动追加下一个，
// 最多支持 30 张参考图 / 10 段参考视频 / 10 段参考音频。
const GROUPS = [
    ["ref_image_", "IMAGE", 30],
    ["ref_video_", "VIDEO", 10],
    ["ref_audio_", "AUDIO", 10],
];

function syncSlots(node) {
    if (!Array.isArray(node.inputs)) return;
    let changed = false;

    for (const [prefix, type, max] of GROUPS) {
        const pattern = new RegExp(`^${prefix}(\\d+)$`);
        let lastConnected = 0;

        for (const input of node.inputs) {
            const match = pattern.exec(input.name);
            if (match && input.link != null) {
                lastConnected = Math.max(lastConnected, Number(match[1]));
            }
        }

        const visible = Math.min(max, Math.max(2, lastConnected + 1));

        // 从后往前移除超出 visible 且未连线的槽位，避免影响前面端口的索引
        for (let idx = node.inputs.length - 1; idx >= 0; idx--) {
            const input = node.inputs[idx];
            const match = pattern.exec(input.name);
            if (match && Number(match[1]) > visible && input.link == null) {
                node.removeInput(idx);
                changed = true;
            }
        }

        // 补齐 1..visible 的端口
        for (let i = 1; i <= visible; i++) {
            const name = `${prefix}${i}`;
            if (!node.inputs.some((input) => input.name === name)) {
                node.addInput(name, type, { shape: 7 });
                changed = true;
            }
        }
    }

    if (changed) {
        node.setSize([node.size[0], node.computeSize()[1]]);
        node.setDirtyCanvas(true, true);
    }
}

const queued = new WeakSet();
function schedule(node) {
    if (queued.has(node)) return;
    queued.add(node);
    queueMicrotask(() => {
        queued.delete(node);
        syncSlots(node);
    });
}

app.registerExtension({
    name: "QAQ.Seedance25.ProgressiveSlots",
    beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== "Seedance25APINode") return;
        for (const method of ["onNodeCreated", "onConfigure", "onConnectionsChange"]) {
            const previous = nodeType.prototype[method];
            nodeType.prototype[method] = function (...args) {
                const result = previous?.apply(this, args);
                schedule(this);
                return result;
            };
        }
    },
});
