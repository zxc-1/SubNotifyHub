"""Native share provider probes.

当前没有任何 provider 注册 native probe：所有来源都经 OpenList 读取。
这里保留为扩展点——若某个 provider 将来提供可直接取哈希/直链的原生接口，
在此实现 `NativeProbe` 协议并注册到 `runtime_factory` 的 `native_probes`。
注意：空 registry 不代表失败，见 `native_probe.NativeProbeRegistry.probe`。
"""
