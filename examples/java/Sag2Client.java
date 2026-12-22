package com.example.sag2;

import java.util.Map;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

/**
 * Minimal Spring Boot client for the SAG2 HTTP knowledge service.
 * Inject this client into the existing upload/knowledge service.
 */
@Component
public class Sag2Client {

    private final RestClient client;

    public Sag2Client(
            RestClient.Builder builder,
            @Value("${sag2.base-url:http://localhost:8080}") String baseUrl,
            @Value("${sag2.api-key:}") String apiKey) {

        RestClient.Builder configured = builder.baseUrl(baseUrl);
        if (apiKey != null && !apiKey.isBlank()) {
            configured.defaultHeader("X-API-Key", apiKey);
        }
        this.client = configured.build();
    }

    public Knowledge create(KnowledgeRequest request) {
        return client.post()
                .uri("/api/v1/knowledge")
                .contentType(MediaType.APPLICATION_JSON)
                .body(request)
                .retrieve()
                .body(Knowledge.class);
    }

    public Knowledge update(String id, KnowledgeRequest request) {
        return client.put()
                .uri("/api/v1/knowledge/{id}", id)
                .contentType(MediaType.APPLICATION_JSON)
                .body(request)
                .retrieve()
                .body(Knowledge.class);
    }

    public void delete(String id) {
        client.delete()
                .uri("/api/v1/knowledge/{id}", id)
                .retrieve()
                .toBodilessEntity();
    }

    public Map<String, Object> search(SearchRequest request) {
        return client.post()
                .uri("/api/v1/search")
                .contentType(MediaType.APPLICATION_JSON)
                .body(request)
                .retrieve()
                .body(new ParameterizedTypeReference<>() {});
    }

    public record KnowledgeRequest(
            String title,
            String text,
            String source,
            Map<String, Object> metadata) {}

    public record Knowledge(
            String id,
            String title,
            String text,
            String source,
            Map<String, Object> metadata,
            String created_at,
            String updated_at) {}

    public record SearchRequest(
            String query,
            int candidate_k,
            int seed_k,
            int max_hops,
            int expansion_term_limit) {

        public SearchRequest(String query) {
            this(query, 100, 10, 2, 20);
        }
    }
}
