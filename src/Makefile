###===============================================================================
# Copyright     : Copyright (C), 2007-2009, Hisilicon Technologies Co., Ltd.
# File name     : Makefile
# Author        : c00149401
# Version       : 1.0
# Date          : 2014-11-04
# Description   :
# Others        :
# Proc List     :
# History       :
#               : 
#               Makefile should be located in src directory
#===============================================================================
# ------------------------------------------------------------------------------
#  IP_NAME should be same as directory name
IP_NAME := ChiRingFabric
# Modify the following variables according to your own system environments.
# ------------------------------------------------------------------------------
# 1.Here is the list of SOURCES which should be compiled.
SOURCES     := $(wildcard *.cpp) 
OBJS     := $(patsubst %.cpp,%.o, $(SOURCES))

SOC_PATH:= ../../../

ifndef BOOST_HOME
	BOOST_HOME := $(MODULE_IP_PATH)/3rdparty/boost/1.60.0
endif
ifndef SYSTEMC_HOME
	SYSTEMC_HOME := $(MODULE_IP_PATH)/3rdparty/systemc/2.3.1_gcc_5.4
endif

# 2.Here is the list of directories of HEADERS which should be included.
OTS_INCLUDE_DIR:= ${SYSTEMC_HOME}/include 			\
			$(BOOST_HOME)/include

INCLUDE_DIR :=                                                 \
    ../include	\
	$(SOC_PATH)/GEM5/util/gem5_systemc_module  \
	$(SOC_PATH)/GEM5/build/ARM \
	../../chi_interface/include	\
	../../PMU/include 		\
	../../ParSim/include \
	../../Utility \
    ../../3rdparty/spdlog/include \
    ../../3rdparty/toml11/include \
	../../SoC_MP_1982/include \
	


# 3.Here is the output file name.
OUTPUT      :=  ../lib/lib$(IP_NAME).so
OUTPUT_S      :=  ../lib/lib$(IP_NAME).a

# 4.Here is the list of shared libraries which should be linked.
LIBRARIES   :=                                                   \

# 5.Here is the list of directories of LIBRARIES which should be linked.
LIBRARY_DIR :=                                                  \
		$(SYSTEMC_HOME)/lib-linux64/	\
		../../chi_interface/lib


# 6. Macros and compiler flags
MACROS      :=                                                 \
    CPU_INTEL                                                  \
    LINUX                                                      \
	OSCI
#    __cplusplus

tile ?=0  ##default is 0, and it can be set when call " make tile =1 " to decide whether we need kisdon_tile
ifndef pg
	GPROF := 
else
	GPROF := -pg
endif
ifndef SOC_CFLAG
	SOC_CFLAG = -O0 -g
endif
#SOC_CFLAG = -O3 -g 

CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D RING_PERF -D RING_DEBUG 
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF)  -D RING_PERF 
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0  -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF)  -D RING_PERF -O0 -g -D RING_PERF
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D RING_DEBUG
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D RING_PERF
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D RING_PERF
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D Ring_DatCnt
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF)
#CXXFLAGS    := -MMD -DCONNECT_KISDON_TILE=$(tile) -DENHANCE_RING_2=0 -DENHANCE_RING_1=0 ${SOC_CFLAG} -fpic  -std=c++0x -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare -Wno-comment -Wno-reorder -Wno-unused-variable $(GPROF) -D RING_PERF -D RING_DEBUG -D RING_DatCnt
LDFLAGS     := -shared
LDFLAGS_Static :=
CXXFLAGS   += $(addprefix -isystem,$(OTS_INCLUDE_DIR))
CXXFLAGS   += $(addprefix -I,$(INCLUDE_DIR))
CXXFLAGS   += $(addprefix -D,$(MACROS))

DEPDIR := .d
$(shell mkdir -p $(DEPDIR) >/dev/null)
DEPFLAGS = -MT $@ -MMD -MP -MF $(DEPDIR)/$*.Td
# -fpermissive
BUILDSTATICLIB := ar -rcs

# 7.Here is the compiler.
CC          := g++
CXX			:= g++
BB          := ar
RM		:= rm -f

COMPILE.c = $(CC) $(DEPFLAGS) $(CFLAGS) $(CPPFLAGS)  $(GPROF_OPT) $(INCPATH) -c
COMPILE.cc = $(CXX) $(DEPFLAGS) $(CXXFLAGS) $(CPPFLAGS) $(GPROF_OPT) $(INCPATH) -c
POSTCOMPILE = @mv -f $(DEPDIR)/$*.Td $(DEPDIR)/$*.d && touch $@

# 8. Compile process
%.o : %.cpp
%.o : %.cpp $(DEPDIR)/%.d
	$(COMPILE.cc) $(OUTPUT_OPTION) $<
	$(POSTCOMPILE)

%.o : %.cc
%.o : %.cc $(DEPDIR)/%.d
	$(COMPILE.cc) $(OUTPUT_OPTION) $<
	$(POSTCOMPILE)

%.o : %.cxx
%.o : %.cxx $(DEPDIR)/%.d
	$(COMPILE.cc) $(OUTPUT_OPTION) $<
	$(POSTCOMPILE)	

%.o : %.C
%.o : %.C $(DEPDIR)/%.d
	$(COMPILE.c) $(OUTPUT_OPTION) $<
	$(POSTCOMPILE)

%.o : %.c
%.o : %.c $(DEPDIR)/%.d
	$(COMPILE.c) $(OUTPUT_OPTION) $<
	$(POSTCOMPILE)


all : $(OUTPUT)

clean :
	$(RM) $(OBJS)
	$(RM) $(OUTPUT)
	$(RM) $(OUTPUT_S)

rebuild : distclean all

$(OUTPUT) : $(OBJS)
	$(CC) -o  $(OUTPUT) $(OBJS) $(LDFLAGS)  

static : $(OUTPUT_S)
	@$(RM) $(DEPS)
	@$(RM) $(OBJS)
$(OUTPUT_S) : $(OBJS)
	$(BUILDSTATICLIB)  $(OUTPUT_S) $(OBJS) $(LDFLAGS_Static)

# . Auto dependency generation 
$(DEPDIR)/%.d: ;
.PRECIOUS: $(DEPDIR)/%.d
include $(wildcard $(patsubst %,$(DEPDIR)/%.d,$(basename $(SOURCES))))
