"""
Genera los scripts de ejecucion del escenario Europa + Asia a partir de los de Test_SF_TP (solo se leen):

    sh_scripts/all_2000_dataset.sh                          <- Test_SF_TP/sh_scripts/all_1000_dataset.sh
    sh_scripts/N_2000/sftp_dataset_generatio_<g>.sh         <- Test_SF_TP/sh_scripts/N_1000/sftp_dataset_generatio_<g>.sh
    Robustness_closed_loop_SFTP/run_scripts/run_EA_<alt>.sh <- Test_SF_TP/Robustness_closed_loop_SFTP/run_scripts/run_EU_<alt>.sh
    Robustness_closed_loop_SFTP/run_scripts/run_all.sh      <- Test_SF_TP/Robustness_closed_loop_SFTP/run_scripts/run_all.sh

Cambios: carpeta de trabajo Test_SF_TP_EuropeAsia, rutas de los .ini, EU_ -> EA_, N_1000 -> N_2000, conteo de corridas
de los comentarios y, en el dataset, borrado de los .vec vacios (igual que en los scripts del lazo cerrado: con
**.vector-recording = false OMNeT++ igual crea el .vec con su cabecera).

Uso:  python3 make_run_scripts.py
"""
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                                 # Test_SF_TP_EuropeAsia/
sys.path.insert(0, HERE)
import design                                                                # noqa: E402

TEST_SF_TP = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP"   # plantillas: SOLO lectura
GENERATION_SCRIPTS = os.path.join(TEST_SF_TP, "sh_scripts")
CLOSED_LOOP_SCRIPTS = os.path.join(TEST_SF_TP, "Robustness_closed_loop_SFTP", "run_scripts")
N_FOLDER = f"N_{design.N_DEVICES}"

DROP_EMPTY_VECTORS = '''
# Con **.vector-recording = false los .vec no tienen datos, pero OMNeT++ igual los crea con la cabecera (copia del .ini y
# declaraciones de vectores). Se borran SOLO si no tienen ninguna linea de datos.
drop_empty_vectors () {
    local dir="$1" removed=0 f
    [ -d "$dir" ] || return 0
    while IFS= read -r -d '' f; do
        if ! grep -q '^[0-9]' "$f"; then
            rm -f "$f" "${f%.vec}.vci"
            removed=$((removed + 1))
        fi
    done < <(find "$dir" -name '*.vec' -print0)
    echo "    .vec vacios borrados: $removed"
}
'''


def replace_checked(text, old, new, expected, label):
    """
    Input:
        text, old, new  str
        expected        int: cuantas veces debe aparecer old
        label           str
    Descripcion:
        Reemplazo literal con comprobacion del numero de apariciones.
    Output:
        str
    """
    count = text.count(old)
    if count != expected:
        raise ValueError(f"{label}: se esperaban {expected} apariciones de {old!r} y hay {count}")
    return text.replace(old, new)


def count_runs(ini_path):
    """
    Input:
        ini_path    str
    Descripcion:
        Corridas de un .ini: repeat x producto del largo de cada iteracion ${...} que no es paralela (sin '!').
    Output:
        int
    """
    text = open(ini_path).read()
    repeat = int(re.search(r"^repeat\s*=\s*(\d+)", text, flags=re.MULTILINE).group(1))
    runs = repeat
    for line in text.splitlines():
        line = line.split("#")[0]
        for body in re.findall(r"\$\{([^}]*)\}", line):
            if "!" in body:
                continue
            values = body.split("=", 1)[1] if re.match(r"^\s*\w+\s*=", body) else body
            runs *= len(values.split(","))
    return runs


BATCH_NOTE = ("# -b 1: una corrida por proceso. Con lotes, si una corrida aborta (p. ej. 'Received frame from upper layer\n"
              "# while already transmitting' en Ter_Phy_LoRaRadio) opp_runall salta las demas corridas de ese lote.\n")


def one_run_per_process(text, label):
    """
    Input:
        text    str: script
        label   str: para el mensaje de error
    Descripcion:
        Agrega -b 1 a cada opp_runall, con un comentario que explica por que.
    Output:
        str
    """
    count = text.count("opp_runall -j $JOBS opp_run")
    if count == 0:
        raise ValueError(f"{label}: no hay 'opp_runall -j $JOBS opp_run'")
    return text.replace("opp_runall -j $JOBS opp_run", BATCH_NOTE + "opp_runall -j $JOBS -b 1 opp_run")



def write_script(path, text):
    """
    Input:
        path    str
        text    str
    Descripcion:
        Escribe el script y lo deja ejecutable.
    Output:
        (ninguno)
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def generation_scripts():
    """
    Input:
        (ninguno)
    Descripcion:
        Un script por generacion (train, test, val como el original) y el que los lanza todos.
    Output:
        (ninguno)
    """
    for generation in design.GENERATIONS:
        name = f"sftp_dataset_generatio_{generation}.sh"
        text = open(os.path.join(GENERATION_SCRIPTS, "N_1000", name)).read()
        text = replace_checked(text, 'cd "$PROJECT_DIR/simulations/Test_SF_TP/"',
                               'cd "$PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/" || exit 1', 1, "cd")
        for split in design.SPLITS:
            text = replace_checked(text, f'-f "1000_devices/Test_SFTP_DS_Generation_{generation}_{split}.ini"',
                                   f'-f "Test_SFTP_DS_Generation_{generation}_{split}.ini"', 1, f"-f {split}")

        runs = []
        for split in design.SPLITS:
            runs.append(f"{split} {count_runs(os.path.join(ROOT, f'Test_SFTP_DS_Generation_{generation}_{split}.ini'))}")
        header = (f"# Europa + Asia, N = {design.N_DEVICES}, generacion {generation}: corridas {', '.join(runs)}\n"
                  "# Generado por Test_SF_TP_EuropeAsia/tools/make_run_scripts.py\n")
        text = text.replace("#!/bin/bash\n", "#!/bin/bash\n" + header, 1)
        text = one_run_per_process(text, name)
        text = text.rstrip("\n") + "\n" + DROP_EMPTY_VECTORS + f'\ndrop_empty_vectors "results/{N_FOLDER}"\n'
        write_script(os.path.join(ROOT, "sh_scripts", N_FOLDER, name), text)

    text = open(os.path.join(GENERATION_SCRIPTS, "all_1000_dataset.sh")).read()
    text = replace_checked(text, "./N_1000/", f"./{N_FOLDER}/", len(design.GENERATIONS), "all")
    text = text.replace("#!/bin/bash\n", "#!/bin/bash\n# Europa + Asia: ejecutar desde Test_SF_TP_EuropeAsia/sh_scripts/\n", 1)
    write_script(os.path.join(ROOT, "sh_scripts", f"all_{design.N_DEVICES}_dataset.sh"), text)


def closed_loop_script(template_name, scenarios):
    """
    Input:
        template_name   str: run_EU_<alt>.sh o run_all.sh
        scenarios       lista de int: altitudes que lanza el script, en el orden de la plantilla
    Descripcion:
        Adapta un script del lazo cerrado a Test_SF_TP_EuropeAsia y recalcula los comentarios de corridas.
    Output:
        str
    """
    text = open(os.path.join(CLOSED_LOOP_SCRIPTS, template_name)).read()
    text = text.replace("Robustez_closed_loop_SFTP/tools/make_run_scripts.py",
                        "Test_SF_TP_EuropeAsia/tools/make_run_scripts.py")
    text = text.replace("la carpeta Robustez_closed_loop_SFTP/ esta dentro de $PROJECT_DIR/simulations/Test_SF_TP/",
                        "la carpeta Robustness_closed_loop_SFTP/ esta dentro de $PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/")
    text = text.replace("modelo y scaler de alpha 0.98 copiados en Test_SF_TP/mlmodels/N_1000/ (ver README.md)",
                        "PROVISIONAL, modelo de Europa N = 1000 en Test_SF_TP_EuropeAsia/mlmodels/N_1000/; "
                        "reemplazar por el reentrenado (ver README.md)")
    text = text.replace('cd "$PROJECT_DIR/simulations/Test_SF_TP/"', 'cd "$PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/"')
    text = text.replace("no existe $PROJECT_DIR/simulations/Test_SF_TP/Robustness_closed_loop_SFTP",
                        "no existe $PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/Robustness_closed_loop_SFTP")
    for alt in scenarios:
        text = text.replace(f"EU_{alt}", f"EA_{alt}")
    text = text.replace("/N_1000/", f"/{N_FOLDER}/")

    def recount(match):
        alt = match.group(1)
        folder = os.path.join(ROOT, "Robustness_closed_loop_SFTP", f"EA_{alt}", N_FOLDER)
        inis = sorted(f for f in os.listdir(folder) if f.endswith(".ini"))
        total = sum(count_runs(os.path.join(folder, ini)) for ini in inis)
        return f"# N = {design.N_DEVICES}: {len(inis)} .ini, {total} corridas   (EA_{alt})"

    blocks = text.split('echo "########## Escenario EA_')
    for position in range(1, len(blocks)):
        alt = blocks[position][:3]
        blocks[position] = re.sub(r"# N = 1000: \d+ \.ini, \d+ corridas",
                                  lambda m, a=alt: recount(re.match(r"(\d+)", a)), blocks[position], count=1)
    text = 'echo "########## Escenario EA_'.join(blocks)

    if "opp_runall" in text:
        text = one_run_per_process(text, template_name)

    leftovers = ["EU_", "simulations/Test_SF_TP/"] + (["N_1000"] if N_FOLDER != "N_1000" else [])
    for leftover in leftovers:
        if leftover in text:
            raise ValueError(f"{template_name}: queda '{leftover}' sin adaptar")
    return text


def closed_loop_scripts():
    """
    Input:
        (ninguno)
    Descripcion:
        run_EA_<alt>.sh y run_all.sh del lazo cerrado.
    Output:
        (ninguno)
    """
    out_dir = os.path.join(ROOT, "Robustness_closed_loop_SFTP", "run_scripts")
    for alt in design.CLOSED_LOOP["alts"]:
        write_script(os.path.join(out_dir, f"run_EA_{alt}.sh"), closed_loop_script(f"run_EU_{alt}.sh", [alt]))
    write_script(os.path.join(out_dir, "run_all.sh"), closed_loop_script("run_all.sh", list(design.CLOSED_LOOP["alts"])))


def main():
    generation_scripts()
    closed_loop_scripts()
    for folder in (os.path.join(ROOT, "sh_scripts"), os.path.join(ROOT, "Robustness_closed_loop_SFTP", "run_scripts")):
        for base, _, files in os.walk(folder):
            for name in sorted(files):
                print(os.path.relpath(os.path.join(base, name), ROOT))


if __name__ == "__main__":
    main()
