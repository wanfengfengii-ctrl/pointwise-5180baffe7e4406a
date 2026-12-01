import argparse
from dataclasses import dataclass
from pathlib import Path


SAMPLE_DIRECTORY = Path(__file__).resolve().parents[2] / 'samples'


@dataclass(frozen=True)
class RuntimeConfig:
    action: str
    database: Path | None
    port: int


def read_config(argv=None):
    parser = argparse.ArgumentParser(description='科学馆双屏标本比对服务')
    parser.add_argument('action', choices=('init', 'serve', 'demo'))
    parser.add_argument('--database', type=Path, help='工作数据库路径')
    parser.add_argument('--port', type=int, help='本机服务端口')
    options = parser.parse_args(argv)
    if options.action == 'demo' and options.database is not None:
        parser.error('演示自行创建独立临时数据库')
    if options.action != 'demo' and options.database is None:
        parser.error('初始化或服务需要 --database')
    if options.port is not None and (options.action != 'serve' or not 0 <= options.port <= 65535):
        parser.error('仅 serve 可指定 0 至 65535 的端口')
    return RuntimeConfig(options.action, options.database, options.port if options.port is not None else 8765)
