import { orderConfig } from "@saig/ui/vite";

// 题号、标题、后端端口都从 ../order.toml 读，这里不用改
export default orderConfig(import.meta.url);
