CC = gcc
CFLAGS = -Wall -Wextra -O2 -mwindows
LIBS = -lcomctl32

SRCDIR = src
GUIDIR = $(SRCDIR)/gui
DBDIR = $(SRCDIR)/db
UTILDIR = $(SRCDIR)/util
BINDIR = bin

SRCS = $(SRCDIR)/main.c \
       $(GUIDIR)/window.c \
       $(GUIDIR)/connect_dlg.c \
       $(GUIDIR)/backup_dlg.c \
       $(GUIDIR)/restore_dlg.c \
       $(DBDIR)/oci_connect.c \
       $(DBDIR)/oci_query.c \
       $(UTILDIR)/cmd_exec.c \
       $(UTILDIR)/file_utils.c

OBJS = $(SRCS:.c=.o)

TARGET = $(BINDIR)/oracle_helper.exe

all: $(TARGET)

$(TARGET): $(OBJS)
	@if not exist $(BINDIR) mkdir $(BINDIR)
	$(CC) $(CFLAGS) -o $@ $(OBJS) $(LIBS)

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

clean:
	del /f /q $(OBJS) 2>nul
	del /f /q $(TARGET) 2>nul

.PHONY: all clean