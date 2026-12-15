PYTHON ?= python3
ASM86 ?= cpm86_asm86
ROM_DIR ?= rom

.PHONY: all kernel check check-live run clean stm-basic.img stm-basic.imd
all: kernel
	$(PYTHON) -B tools/image.py

kernel:
	$(MAKE) -C kernel

stm-basic.img stm-basic.imd: all

check: all
	$(MAKE) -C kernel check
	$(PYTHON) -B tools/check.py

check-live: check
	$(PYTHON) -B tools/check_kernel.py --rom-dir "$(ROM_DIR)" --asm86 "$(ASM86)"
	$(PYTHON) -B tools/check_live.py --rom-dir "$(ROM_DIR)"

run: all
	./stm

clean:
	$(MAKE) -C kernel clean
	rm -f stm-basic.img stm-basic.imd basic.stm
