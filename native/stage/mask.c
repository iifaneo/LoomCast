/* Pillow's line and ellipse primitives can draw on caller-owned L-mode rows.
 * No interpreter or image object is needed for a strip. */
#include "Imaging.h"
#include "mask.h"

static __declspec(thread) int lc_failed;
void *ImagingError_MemoryError(void) {
    lc_failed = 1;
    return NULL;
}

/* ImagingDrawBitmap in Draw.c references a full-image paste operation. The
 * strip renderer only accepts line/ellipse/pieslice commands. */
int ImagingFill2(Imaging into, const void *ink, Imaging mask, int x0, int y0, int x1, int y1) {
    lc_failed = 1;
    return -1;
}

int lc_draw(unsigned char **rows, int width, int height, const LC_Command *items,
            size_t count, int offset) {
    struct ImagingMemoryInstance image = {0};
    const int ink = 255;
    image.mode = IMAGING_MODE_L;
    image.xsize = image.linesize = width;
    image.ysize = height;
    image.bands = image.pixelsize = 1;
    image.image8 = rows;
    image.image = (char **)rows;
    lc_failed = 0;
    for (size_t i = 0; i < count; ++i) {
        const LC_Command *cmd = items + i;
        const int x0 = cmd->left, x1 = cmd->right, y0 = cmd->top-offset, y1 = cmd->bottom-offset;
        const int pad = (cmd->width > 0 ? cmd->width : 0) + 2;
        if ((y0 < -pad && y1 < -pad) || (y0 >= height+pad && y1 >= height+pad)) continue;
        int status;
        if (cmd->width > 1) {
            status = ImagingDrawWideLine(&image, x0, y0, x1, y1, &ink, cmd->width, 0, NULL);
        } else if (cmd->width == 1) {
            status = ImagingDrawLine(&image, x0, y0, x1, y1, &ink, 0);
            if (cmd->end_point && !status) status = ImagingDrawPoint(&image, x1, y1, &ink, 0);
        } else if (cmd->width == 0) {
            status = ImagingDrawEllipse(&image, x0, y0, x1, y1, &ink, 1, 1, 0);
        } else {
            status = ImagingDrawPieslice(&image, x0, y0, x1, y1, cmd->start, cmd->end, &ink, 1, 1, 0);
        }
        if (lc_failed || status) return 0;
    }
    return 1;
}
