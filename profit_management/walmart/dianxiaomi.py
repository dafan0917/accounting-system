"""Prepare Dianxiaomi export data for Walmart profit reconciliation."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile


ORDER_FIELDS = {
    "发货日期": ("发货时间",),
    "沃尔玛单号": ("订单号",),
    "平台单号": ("包裹号",),
    "物流单号": ("订单运单单号", "运单号"),
    "平台账号": ("店铺账号",),
    "平台渠道": ("平台渠道",),
    "订单状态": ("订单状态",),
}
INVENTORY_FIELDS = {name: (name,) for name in ("订单单号", "新价格", "变动", "类型")}
EXPORT_TIMESTAMP = re.compile(r"_(\d{14})(\d{3})?(?=_|$)")


def latest_export(directory, prefix):
    files = [path for path in directory.rglob("*")
             if path.is_file() and path.suffix.lower() == ".xlsx"
             and path.name.lower().startswith(prefix)]
    if not files:
        raise ValueError(f"{directory} 下找不到以 {prefix} 开头的 Excel 文件")

    def export_time(path):
        match = EXPORT_TIMESTAMP.search(path.stem)
        if match:
            try:
                return datetime.strptime(match[1] + (match[2] or "000"), "%Y%m%d%H%M%S%f")
            except ValueError:
                pass
        return datetime.fromtimestamp(path.stat().st_mtime)

    timestamps = {path: export_time(path) for path in files}
    latest = max(timestamps.values())
    matches = [path for path, timestamp in timestamps.items() if timestamp == latest]
    if len(matches) != 1:
        raise ValueError(f"找到多个同一时间的 {prefix} 导出，请显式指定文件")
    return matches[0]


def read_rows(path, fields):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("请先安装 requirements-walmart.txt 中的 Excel 读取依赖") from exc

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        # Dianxiaomi exports can declare A1 as the entire used range.
        sheet.reset_dimensions()
        rows = sheet.values
        headers = {str(value).strip(): i for i, value in enumerate(next(rows, ())) if value is not None}
        columns = {field: next((headers[name] for name in aliases if name in headers), None)
                   for field, aliases in fields.items()}
        missing = [" / ".join(fields[field]) for field, index in columns.items() if index is None]
        if missing:
            raise ValueError(f"{path.name} 缺少列 {', '.join(missing)}")
        for row_number, row in enumerate(rows, start=2):
            values = {field: row[index] if index < len(row) else None for field, index in columns.items()}
            if any(value is not None and value != "" for value in values.values()):
                yield row_number, values
    finally:
        book.close()


def text(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat().replace("T", " ")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip() if value is not None else None


def iter_walmart_orders(order_file):
    for _, row in read_rows(order_file, ORDER_FIELDS):
        if (text(row.pop("平台渠道")) or "").casefold() in {"walmart", "沃尔玛"}:
            yield {field: text(value) for field, value in row.items()}


def extract(order_file, inventory_file):
    orders = list(iter_walmart_orders(order_file))
    inventory = []
    costs = {}
    for row_number, row in read_rows(inventory_file, INVENTORY_FIELDS):
        order_number = text(row["订单单号"])
        if text(row["类型"]) != "出库" or not order_number:
            continue
        try:
            price = Decimal(str(row["新价格"]).strip().replace(",", ""))
            movement = Decimal(str(row["变动"]).strip().replace(",", ""))
            if not price.is_finite() or not movement.is_finite():
                raise InvalidOperation
        except InvalidOperation as exc:
            raise ValueError(f"{inventory_file.name} 第 {row_number} 行的「新价格」或「变动」无效") from exc
        cost = price * abs(movement)
        inventory.append({"订单单号": order_number, "新价格": format(price, "f"),
                          "变动": format(movement, "f"), "采购成本": format(cost, "f")})
        costs[order_number] = costs.get(order_number, Decimal(0)) + cost

    return {
        "sources": {"order": order_file.name, "churukujilu": inventory_file.name},
        "orders": orders,
        "inventory": inventory,
        "purchase_cost_by_order": {number: format(cost, "f") for number, cost in costs.items()},
    }


def add_arguments(parser, *, inputs, reports):
    parser.add_argument("--input-dir", type=Path, default=inputs, help="店小秘导出目录")
    parser.add_argument("--order-file", type=Path, help="指定订单 Excel，默认按前缀选最新文件")
    parser.add_argument("--inventory-file", type=Path, help="指定出入库 Excel，默认按前缀选最新文件")
    parser.add_argument("--output", type=Path, default=reports / "店小秘_沃尔玛取数.json", help="输出 JSON 路径")


def run(args, _parser):
    try:
        order = args.order_file or latest_export(args.input_dir, "order")
        inventory = args.inventory_file or latest_export(args.input_dir, "churukujilu")
        result = extract(order, inventory)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=args.output.parent, suffix=".tmp", delete=False) as tmp:
            temporary = Path(tmp.name)
        try:
            temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(args.output)
        finally:
            temporary.unlink(missing_ok=True)
    except (BadZipFile, OSError, RuntimeError, ValueError) as exc:
        print(f"店小秘取数失败：{exc}", file=sys.stderr)
        return 1
    print(f"沃尔玛订单 {len(result['orders'])} 行，出库明细 {len(result['inventory'])} 行，"
          f"采购成本按 {len(result['purchase_cost_by_order'])} 个订单汇总。输出 {args.output.resolve()}")
    return 0
