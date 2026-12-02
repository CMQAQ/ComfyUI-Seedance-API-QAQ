import { app } from "../../scripts/app.js";

// 1. Seedream 5.5 自定义宽高动态显隐（对齐同事 Comfly Seedream 5.5 交互：仅当 aspect_ratio=custom 时显示 custom_width / custom_height）
const DIMENSIONS = ["custom_width", "custom_height"];
const PRESET_OPTIONS = ["background", "output_format"];
const LAYOUT_GROUP = [...DIMENSIONS, ...PRESET_OPTIONS];

function arrangeWidgets(node, group) {
    const widgets = node.widgets ?? [];
    const start = widgets.findIndex((w) => w.name === "aspect_ratio") + 1;
    if (!start) return;
    const ordered = group.map((name) => widgets.find((w) => w.name === name));
    if (ordered.some((w) => !w)) return;
    if (ordered.every((w, i) => widgets[start + i] === w)) return;
    const remaining = widgets.filter((w) => !LAYOUT_GROUP.includes(w.name));
    remaining.splice(start, 0, ...ordered);
    node.widgets = remaining;
}

function syncDimensionVisibility(node, resize = true) {
    const ratio = node.widgets?.find((w) => w.name === "aspect_ratio");
    if (!ratio) return;
    const hidden = ratio.value !== "custom";
    const fields = node.widgets.filter((w) => DIMENSIONS.includes(w.name));
    if (fields.every((w) => w.hidden === hidden)) return;
    const oldHeight = node.computeSize()[1];
    for (const widget of fields) widget.hidden = hidden;
    const minHeight = node.computeSize()[1];
    const height = node.size[1] + (resize ? minHeight - oldHeight : 0);
    node.setSize([node.size[0], Math.max(minHeight, height)]);
    node.setDirtyCanvas(true, true);
}

// 2. Seedream 5.0 & 5.5 参考图渐进端口（默认展示 2 个，连上最后一个自动追加至最多 10 张）
function syncRefImageSlots(node) {
    if (!Array.isArray(node.inputs)) return;
    const pattern = /^ref_image_(\d+)$/;
    let lastConnected = 0;
    for (const input of node.inputs) {
        const m = pattern.exec(input.name);
        if (m && input.link != null) lastConnected = Math.max(lastConnected, Number(m[1]));
    }
    const visible = Math.min(10, Math.max(2, lastConnected + 1));
    let changed = false;
    for (let idx = node.inputs.length - 1; idx >= 0; idx--) {
        const input = node.inputs[idx];
        const m = pattern.exec(input.name);
        if (m && Number(m[1]) > visible && input.link == null) {
            node.removeInput(idx);
            changed = true;
        }
    }
    for (let i = 1; i <= visible; i++) {
        const name = `ref_image_${i}`;
        if (!node.inputs.some((input) => input.name === name)) {
            node.addInput(name, "IMAGE", { shape: 7 });
            changed = true;
        }
    }
    if (changed) {
        node.setSize([node.size[0], node.computeSize()[1]]);
        node.setDirtyCanvas(true, true);
    }
}

const slotQueued = new WeakSet();
function scheduleSlots(node) {
    if (slotQueued.has(node)) return;
    slotQueued.add(node);
    queueMicrotask(() => {
        slotQueued.delete(node);
        syncRefImageSlots(node);
    });
}

app.registerExtension({
    name: "QAQ.Seedream.DimensionsAndSlots",
    beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== "Seedream55APINode" && nodeData.name !== "SeedreamAPINode") return;
        const proto = nodeType.prototype;
        const is55 = nodeData.name === "Seedream55APINode";

        const created = proto.onNodeCreated;
        proto.onNodeCreated = function (...args) {
            const result = created?.apply(this, args);
            if (is55) {
                arrangeWidgets(this, LAYOUT_GROUP);
                syncDimensionVisibility(this);
            }
            scheduleSlots(this);
            return result;
        };

        const configure = proto.configure;
        proto.configure = function (...args) {
            if (is55) arrangeWidgets(this, [...PRESET_OPTIONS, ...DIMENSIONS]);
            try {
                return configure?.apply(this, args);
            } finally {
                if (is55) {
                    arrangeWidgets(this, LAYOUT_GROUP);
                    syncDimensionVisibility(this, false);
                }
                scheduleSlots(this);
            }
        };

        const onConn = proto.onConnectionsChange;
        proto.onConnectionsChange = function (...args) {
            const result = onConn?.apply(this, args);
            scheduleSlots(this);
            return result;
        };

        if (is55) {
            const serialize = proto.onSerialize;
            proto.onSerialize = function (data) {
                const group = this.widgets?.filter((w) => w.serialize !== false) ?? [];
                const start = group.findIndex((w) => w.name === "aspect_ratio") + 1;
                const values = data.widgets_values;
                if (values && start && LAYOUT_GROUP.every((name, i) => group[start + i]?.name === name)) {
                    const [width, height, background, format] = values.slice(start, start + 4);
                    values.splice(start, 4, background, format, width, height);
                }
                return serialize?.call(this, data);
            };

            const changed = proto.onWidgetChanged;
            proto.onWidgetChanged = function (name, ...args) {
                const result = changed?.call(this, name, ...args);
                if (name === "aspect_ratio") syncDimensionVisibility(this);
                return result;
            };
        }
    },
});
