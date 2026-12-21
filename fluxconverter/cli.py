from pathlib import Path

import typer

from .core.convert import ConvertOptions, Destination, convert_file
from .core.probe import kind_for_path
from .gui.main import main as gui_main

app = typer.Typer(help="FluxConverter", invoke_without_command=True)


@app.callback()
def default(ctx: typer.Context):
    """Open the desktop converter when no command is given."""
    if ctx.invoked_subcommand is None:
        gui_main()


@app.command("gui")
def run_gui():
    """Start the desktop application."""
    gui_main()


@app.command("convert")
def convert_command(
    input_path: Path,
    output_format: str = typer.Option(..., "--to", help="Output format, such as mp3, mp4, or webp."),
    output_dir: Path | None = typer.Option(None, "--out", help="Destination folder."),
):
    """Convert one file."""
    kind = kind_for_path(input_path)
    if kind is None:
        raise typer.BadParameter(f"Unsupported file type: {input_path.suffix}")
    destination = Destination(mode="custom", custom_dir=output_dir or input_path.parent)
    result = convert_file(input_path, ConvertOptions(kind=kind, output_format=output_format), destination)
    typer.echo(result.output_path)


def main():
    app()


if __name__ == "__main__":
    main()
