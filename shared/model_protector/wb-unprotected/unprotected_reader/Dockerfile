FROM alpine:3.20 AS build
RUN apk add --no-cache g++ musl-dev
WORKDIR /src
COPY reader.cpp /src/reader.cpp
RUN mkdir -p /out && g++ -O2 -static -s -o /out/reader /src/reader.cpp

FROM scratch
COPY --from=build /out/reader /reader
ENTRYPOINT ["/reader"]