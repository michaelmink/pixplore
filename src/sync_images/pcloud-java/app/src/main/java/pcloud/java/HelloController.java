package pcloud.java;

import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import org.springframework.web.util.HtmlUtils;

import io.swagger.v3.oas.annotations.Parameter;

import java.io.IOException;
import java.io.InputStream;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

import pcloud.java.pcloud_service.DownloadService;
import pcloud.java.pcloud_service.ListService;


@RestController
public class HelloController {

    private final DownloadService downloadService;
    private final ListService listService;

    public HelloController(DownloadService downloadService, ListService listService) {
        this.downloadService = downloadService;
        this.listService = listService;
    }

    @GetMapping("/health")
    public String health() {
        return "Healthy";
    }

    @GetMapping("/download_file")
    public String downloadBatch(
        @RequestParam(defaultValue = "/Automatic%20Upload/Samsung%20SM-M356B/20250415_173150.jpg") String path,
        @RequestParam(defaultValue = "") String output_path
    ) throws IOException {
        // Call the downloadBatch method from the DownloadService class
        downloadService.downloadFile(path, output_path);

        // print a message to the console indicating that the downloadBatch endpoint was called
        System.out.println("downloadFile endpoint called.");

        return "Download successful.";
    }

    @GetMapping("/stream_file")
    public ResponseEntity<StreamingResponseBody> streamFile(
        @Parameter(description = "pCloud-Pfad des Originals (URL-encoded, nur .jpg/.jpeg)")
        @RequestParam String path
    ) throws IOException {
        InputStream in;
        try {
            in = downloadService.openStream(path);
        } catch (IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, e.getMessage());
        }
        String decodedPath = URLDecoder.decode(path, StandardCharsets.UTF_8);
        String fileName = decodedPath.substring(decodedPath.lastIndexOf('/') + 1);
        StreamingResponseBody body = out -> {
            try (in) {
                in.transferTo(out);
            }
        };
        return ResponseEntity.ok()
            .contentType(MediaType.IMAGE_JPEG)
            .header(HttpHeaders.CONTENT_DISPOSITION,
                ContentDisposition.attachment().filename(fileName, StandardCharsets.UTF_8).build().toString())
            .body(body);
    }

    @GetMapping("/list_files")
    public String listFiles(
        @Parameter(description = "pCloud-Ordner (URL-encoded); Michi: '/Automatic%20Upload/Samsung%20SM-M356B/', Janine: '/Automatic%20Upload/Xiaomi%2024116RACCG/DCIM/camera/'")
        @RequestParam(defaultValue = "/Automatic%20Upload/Samsung%20SM-M356B/") String path,

        @Parameter(description = "Startdatum (inklusive), Format yyyy-MM-dd", example = "2025-01-01")
        @RequestParam(required = false) LocalDate start_date,

        @Parameter(description = "Enddatum (inklusive), Format yyyy-MM-dd", example = "2026-12-31")
        @RequestParam(required = false) LocalDate end_date,

        @Parameter(description = "fester Pfad, Controller erwartet genau das")
        @RequestParam(defaultValue = "/tmp/images/list_files.csv") String output_path,

        @Parameter(description = "das list_files.csv wird runtergeladen und vom Controller verarbeitet.")
        @RequestParam(required = true, defaultValue = "false") Boolean trigger_download,

        @Parameter(description = "zu Testzwecken kann ein Limit gesetzt werden.")
        @RequestParam(required = false) Integer limit
    ) throws IOException {
        // Call the listFiles method from the ListService class
        String result = listService.listFiles(path, start_date, end_date);

        // print a message to the console indicating that the listFiles endpoint was called
        System.out.println("listFiles endpoint called.");

        // apply limit if exists
        if (limit != null && limit > 0) {
            String[] lines = result.split("\n");
            StringBuilder limitedResult = new StringBuilder();
            for (int i = 0; i < Math.min(limit, lines.length); i++) {
                limitedResult.append(lines[i]).append("\n");
            }
            result = limitedResult.toString();
        }

        // print result to the console
        System.out.println("Result from listFiles: " + result);

        // save to a file in /tmp/images/list_files.csv
        if (trigger_download) {
            Path baseDir = Paths.get("/tmp/images").toAbsolutePath().normalize();
            Path resolvedOutputPath = baseDir.resolve(output_path).normalize();
            if (!resolvedOutputPath.startsWith(baseDir)) {
                throw new IllegalArgumentException("Invalid output_path: must be within /tmp/images");
            }
            Files.createDirectories(resolvedOutputPath.getParent());
            Files.write(resolvedOutputPath, result.getBytes());
        }

        return HtmlUtils.htmlEscape(result);
    }

    @GetMapping("/remove_local_file")
    public String removeFile(
        @RequestParam(defaultValue = "/tmp/images/img.jpg") String path
    ) throws IOException {
        // Call the removeFile method from the DownloadService class
        listService.removeLocalFile(path);

        // print a message to the console indicating that the removeFile endpoint was called
        System.out.println("removeFile endpoint called.");

        return "Remove successful.";
    }
}
