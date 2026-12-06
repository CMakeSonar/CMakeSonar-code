# CMakeSonar

## Python version

Python 3.12 or later is recommended.

## Usage

Run these commands from the repository root.

### Analyze a project (`-d`)

```shell
python cmakesonar.py -d "path/to/project"
```

Starts at the project's `CMakeLists.txt` and follows `add_subdirectory()` calls with literal paths. The report is written to `output.ansi` in the project directory.

### Analyze a single file (`-f`)

```shell
python cmakesonar.py -f "path/to/file.cmake"
```

Prints the report to the terminal.

## Reading `.ansi` reports

The report is text with ANSI color codes. Use an ANSI-capable terminal or editor preview to see the colors. Each diagnostic includes its message, source location, and a code excerpt.

## Replication package

The replication package for CMakeSonar is available in the ACM Digital Library.
