import { orderConfig } from "@saig/ui/vite";

// 端口与 ../order.toml 的 port 一致（scripts/new_order.py 会自动填好）
export default orderConfig(8100);
