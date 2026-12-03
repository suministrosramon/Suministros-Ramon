"""Uso:  python -m clasificador            -> abre la ventana
        python -m clasificador --ayuda     -> modo línea de comandos"""
import sys

if len(sys.argv) > 1:
    from .cli import main
else:
    from .app import main

sys.exit(main())
