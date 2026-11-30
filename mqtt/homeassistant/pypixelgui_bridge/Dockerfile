ARG BUILD_FROM
FROM $BUILD_FROM

ARG PYPIXELGUI_REF=main
# Build tools only for packages without a ready-made wheel on this CPU (removed afterwards);
# the bridge itself needs no GUI libraries.
RUN apk add --no-cache git jpeg zlib libwebp \
 && apk add --no-cache --virtual .build-deps build-base jpeg-dev zlib-dev libwebp-dev \
 && pip install --no-cache-dir "pypixelcolor>=0.5.0" Pillow certifi "truststore>=0.9" "paho-mqtt>=2.0" \
 && pip install --no-cache-dir --no-deps \
      "pypixelgui @ git+https://github.com/Tahtk3v/pypixelgui.git@${PYPIXELGUI_REF}" \
      "pypixelgui-mqtt @ git+https://github.com/Tahtk3v/pypixelgui.git@${PYPIXELGUI_REF}#subdirectory=mqtt" \
 && apk del .build-deps

COPY run.sh /run.sh
RUN chmod a+x /run.sh
CMD ["/run.sh"]
