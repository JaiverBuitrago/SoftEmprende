import os
import sys

# Asegura que el paquete `app` sea importable al ejecutar pytest desde la raíz de fase1
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
