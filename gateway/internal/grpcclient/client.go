package grpcclient

import (
	"context"
	"fmt"

	"github.com/meridian/docmind/gateway/internal/pb"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
)

// Client wraps the generated RagWorker gRPC client connection.
type Client struct {
	conn   *grpc.ClientConn
	worker pb.RagWorkerClient
	target string
}

// New opens a gRPC channel to the Python RAG worker.
func New(target string) (*Client, error) {
	conn, err := grpc.NewClient(
		target,
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithDefaultCallOptions(
			grpc.MaxCallRecvMsgSize(32*1024*1024),
			grpc.MaxCallSendMsgSize(32*1024*1024),
		),
	)
	if err != nil {
		return nil, fmt.Errorf("create grpc client for %s: %w", target, err)
	}
	return &Client{
		conn:   conn,
		worker: pb.NewRagWorkerClient(conn),
		target: target,
	}, nil
}

// Target returns the configured gRPC address.
func (c *Client) Target() string {
	return c.target
}

// Close shuts down the underlying gRPC connection.
func (c *Client) Close() error {
	return c.conn.Close()
}

// EmbedText requests a 384-dim query vector for semantic cache lookup.
func (c *Client) EmbedText(ctx context.Context, text string) (*pb.EmbedResponse, error) {
	return c.worker.EmbedText(ctx, &pb.EmbedRequest{Text: text})
}

// QueryStream opens the server-streaming QueryStream RPC.
func (c *Client) QueryStream(ctx context.Context, req *pb.QueryRequest) (grpc.ServerStreamingClient[pb.QueryEvent], error) {
	return c.worker.QueryStream(ctx, req)
}

// ComputePolicyDiff forwards an RLS-scoped policy diff request.
func (c *Client) ComputePolicyDiff(ctx context.Context, req *pb.DiffRequest) (*pb.DiffResponse, error) {
	return c.worker.ComputePolicyDiff(ctx, req)
}

// IngestDocument forwards uploaded PDF bytes and metadata to the Docling ingestion worker.
func (c *Client) IngestDocument(ctx context.Context, req *pb.IngestRequest) (*pb.IngestResponse, error) {
	return c.worker.IngestDocument(ctx, req)
}
