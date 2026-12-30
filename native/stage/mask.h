#pragma once
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    int left, top, right, bottom;
    int width;  /* positive: line width, zero: ellipse, negative: pieslice */
    int end_point;
    float start, end;
} LC_Command;

int lc_draw(unsigned char **rows, int width, int height, const LC_Command *items,
            size_t count, int offset);
#ifdef __cplusplus
}
#endif
